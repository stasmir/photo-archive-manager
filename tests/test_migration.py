from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import select

from photo_archive.application.migration import service as migration_service
from photo_archive.application.migration.service import (
    execute_migration,
    plan_migration,
)
from photo_archive.infrastructure.database.catalog import (
    InventoryCatalog,
    MediaFileRecord,
    MediaHashRecord,
    MigrationFileRecord,
    MigrationJobRecord,
    VolumeRecord,
)


def _catalog_with_file(tmp_path: Path, content: bytes = b"photo bytes") -> tuple[InventoryCatalog, Path]:
    source = tmp_path / "source"
    source.mkdir()
    media = source / "2024" / "photo.jpg"
    media.parent.mkdir()
    media.write_bytes(content)
    stat = media.stat()
    catalog = InventoryCatalog(tmp_path / "catalog.sqlite3")
    now = datetime.now(UTC)
    with catalog.session() as session, session.begin():
        session.add(VolumeRecord(
            id="disk-1", volume_name="Source", mount_path_last_seen=str(source),
            status="online", first_seen_at=now, last_seen_at=now,
        ))
        record = MediaFileRecord(
            volume_id="disk-1", relative_path="2024/photo.jpg", filename="photo.jpg",
            extension=".jpg", media_kind="image", format_family="image",
            size_bytes=stat.st_size, mtime_ns=stat.st_mtime_ns,
            first_seen_at=now, last_scanned_at=now,
        )
        session.add(record)
        session.flush()
        session.add(MediaHashRecord(
            media_file_id=record.id, sha256=hashlib.sha256(content).hexdigest(),
            size_bytes=stat.st_size, mtime_ns=stat.st_mtime_ns,
            status="hashed", error=None, hashed_at=now,
        ))
    return catalog, source


def test_plan_is_dry_run_and_copy_requires_approval(tmp_path: Path) -> None:
    catalog, source = _catalog_with_file(tmp_path)
    destination = tmp_path / "destination"
    plan = plan_migration(catalog, "disk-1", destination)
    assert plan.ready
    assert not destination.exists()
    with pytest.raises(PermissionError):
        execute_migration(plan)
    assert source.joinpath("2024/photo.jpg").exists()
    assert not destination.exists()


def test_approved_copy_preserves_relative_path_and_verifies_hash(tmp_path: Path) -> None:
    catalog, source = _catalog_with_file(tmp_path)
    destination = tmp_path / "destination"
    plan = plan_migration(catalog, "disk-1", destination)
    result = execute_migration(plan, approved=True, catalog=catalog)
    copied = destination / "2024/photo.jpg"
    assert result.error is None
    assert result.failed_path is None
    assert len(result.copied) == 1
    assert copied.read_bytes() == source.joinpath("2024/photo.jpg").read_bytes()
    assert source.joinpath("2024/photo.jpg").exists()


def test_publish_does_not_require_hard_links(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    catalog, _ = _catalog_with_file(tmp_path)
    destination = tmp_path / "destination"
    plan = plan_migration(catalog, "disk-1", destination)

    def hard_links_are_unavailable(*args: object, **kwargs: object) -> None:
        raise AssertionError("Migration must not depend on os.link")

    monkeypatch.setattr(migration_service.os, "link", hard_links_are_unavailable)
    result = execute_migration(plan, approved=True, catalog=catalog)

    assert result.error is None
    assert (destination / "2024/photo.jpg").read_bytes() == b"photo bytes"


def test_bad_destination_readback_is_rejected_and_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    catalog, _ = _catalog_with_file(tmp_path)
    destination = tmp_path / "destination"
    plan = plan_migration(catalog, "disk-1", destination)
    monkeypatch.setattr(migration_service, "_hash_file", lambda _path: "incorrect")

    result = execute_migration(plan, approved=True, catalog=catalog)

    assert result.failed_path == "2024/photo.jpg"
    assert result.error is not None
    assert "Published destination failed" in result.error
    assert not (destination / "2024/photo.jpg").exists()


def test_publish_does_not_remove_destination_created_by_another_process(
    tmp_path: Path,
) -> None:
    temporary = tmp_path / "temporary.partial"
    destination = tmp_path / "destination.jpg"
    temporary.write_bytes(b"new photo")
    destination.write_bytes(b"existing file")

    with pytest.raises(FileExistsError):
        migration_service._publish_without_overwrite(temporary, destination)

    assert destination.read_bytes() == b"existing file"


def test_existing_destination_is_never_overwritten(tmp_path: Path) -> None:
    catalog, _ = _catalog_with_file(tmp_path)
    destination = tmp_path / "destination"
    existing = destination / "2024/photo.jpg"
    existing.parent.mkdir(parents=True)
    existing.write_bytes(b"keep me")
    plan = plan_migration(catalog, "disk-1", destination)
    assert not plan.ready
    assert plan.items[0].status == "destination_exists"
    with pytest.raises(ValueError):
        execute_migration(plan, approved=True)
    assert existing.read_bytes() == b"keep me"


def test_source_inside_destination_is_rejected(tmp_path: Path) -> None:
    catalog, source = _catalog_with_file(tmp_path)
    with pytest.raises(ValueError, match="must not contain"):
        plan_migration(catalog, "disk-1", source.parent)


def test_missing_hash_baseline_blocks_plan(tmp_path: Path) -> None:
    catalog, _ = _catalog_with_file(tmp_path)
    with catalog.session() as session, session.begin():
        row = session.scalar(select(MediaHashRecord))
        assert row is not None
        session.delete(row)
    plan = plan_migration(catalog, "disk-1", tmp_path / "destination")
    assert not plan.ready
    assert plan.items[0].status == "missing_baseline"


def test_replanning_skips_a_previously_verified_destination_and_records_history(tmp_path: Path) -> None:
    catalog, _ = _catalog_with_file(tmp_path)
    destination = tmp_path / "destination"
    first_plan = plan_migration(catalog, "disk-1", destination)
    first_result = execute_migration(first_plan, approved=True, catalog=catalog)
    assert first_result.error is None

    resumed_plan = plan_migration(catalog, "disk-1", destination)
    assert resumed_plan.ready
    assert resumed_plan.items[0].status == "already_verified"
    resumed_result = execute_migration(resumed_plan, approved=True, catalog=catalog)
    assert resumed_result.error is None
    assert resumed_result.copied == ()

    with catalog.session() as session:
        first_job = session.get(MigrationJobRecord, first_plan.job_id)
        second_job = session.get(MigrationJobRecord, resumed_plan.job_id)
        first_file = session.scalar(select(MigrationFileRecord).where(MigrationFileRecord.job_id == first_plan.job_id))
        second_file = session.scalar(select(MigrationFileRecord).where(MigrationFileRecord.job_id == resumed_plan.job_id))
        assert first_job is not None and first_job.status == "completed"
        assert second_job is not None and second_job.status == "completed"
        assert first_file is not None and first_file.status == "verified"
        assert second_file is not None and second_file.status == "verified"


def test_publish_atomically_moves_complete_file_without_overwrite(tmp_path: Path) -> None:
    temporary = tmp_path / ".photo.jpg.partial"
    destination = tmp_path / "photo.jpg"
    temporary.write_bytes(b"complete verified bytes")

    migration_service._publish_without_overwrite(temporary, destination)

    assert destination.read_bytes() == b"complete verified bytes"
    assert not temporary.exists()

