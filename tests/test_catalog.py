from pathlib import Path

from sqlalchemy import select

from photo_archive.application.scan.service import run_inventory_scan
from photo_archive.infrastructure.filesystem.scanner import ReadOnlyFilesystemScanner
from photo_archive.infrastructure.database.catalog import InventoryCatalog, MediaFileRecord


def test_scan_persists_and_rescan_updates_without_duplicate_rows(tmp_path: Path) -> None:
    root = tmp_path / "disk"
    root.mkdir()
    photo = root / "photo.jpg"
    photo.write_bytes(b"first")
    catalog = InventoryCatalog(tmp_path / "catalog.sqlite3")

    first_job = run_inventory_scan(catalog, ReadOnlyFilesystemScanner(), "volume-1", root, volume_name="Test disk")
    photo.write_bytes(b"second-version")
    second_job = run_inventory_scan(catalog, "volume-1", root, volume_name="Test disk")

    rows = catalog.export_rows("volume-1")
    assert first_job != second_job
    assert len(rows) == 1
    assert rows[0]["size_bytes"] == len(b"second-version")


def test_catalog_directory_is_not_scanned(tmp_path: Path) -> None:
    root = tmp_path / "disk"
    root.mkdir()
    (root / ".photo-archive-manager").mkdir()
    (root / ".photo-archive-manager" / "internal.jpg").write_bytes(b"catalog")
    (root / "actual.jpg").write_bytes(b"media")
    catalog = InventoryCatalog(tmp_path / "catalog.sqlite3")

    run_inventory_scan(catalog, ReadOnlyFilesystemScanner(), "volume-1", root)

    assert [row["filename"] for row in catalog.export_rows("volume-1")] == ["actual.jpg"]



def test_incomplete_scan_is_recorded_as_failed(
    tmp_path: Path, monkeypatch
) -> None:
    from sqlalchemy import select

    from photo_archive.infrastructure.database.catalog import ScanJobRecord
    from photo_archive.infrastructure.filesystem.scanner import ScanIncompleteError

    root = tmp_path / "disk"
    root.mkdir()
    catalog = InventoryCatalog(tmp_path / "catalog.sqlite3")

    class FailingScanner:
        def scan(self, *args, **kwargs):
            raise ScanIncompleteError("permission denied")
            yield  # pragma: no cover - make this a generator


    import pytest

    with pytest.raises(ScanIncompleteError, match="permission denied"):
        run_inventory_scan(catalog, FailingScanner(), "volume-1", root)

    with catalog.session() as session:
        job = session.scalar(select(ScanJobRecord))
        assert job is not None
        assert job.status == "failed"
        assert job.completed_at is None
        assert "ScanIncompleteError" in (job.error_summary or "")


def test_two_roots_on_one_volume_keep_same_named_files_separate(tmp_path: Path) -> None:
    first = tmp_path / "disk" / "first"
    second = tmp_path / "disk" / "second"
    first.mkdir(parents=True)
    second.mkdir(parents=True)
    (first / "IMG_0001.JPG").write_bytes(b"first image")
    (second / "IMG_0001.JPG").write_bytes(b"second image")
    catalog = InventoryCatalog(tmp_path / "catalog.sqlite3")

    run_inventory_scan(catalog, ReadOnlyFilesystemScanner(), "volume-1", first)
    run_inventory_scan(catalog, ReadOnlyFilesystemScanner(), "volume-1", second)

    with catalog.session() as session:
        rows = session.scalars(select(MediaFileRecord).order_by(MediaFileRecord.root_id)).all()
        assert len(rows) == 2
        assert rows[0].relative_path == rows[1].relative_path == "IMG_0001.JPG"
        assert rows[0].root_id != rows[1].root_id


def test_completed_rescan_marks_deleted_and_renamed_files_missing_only_in_that_root(tmp_path: Path) -> None:
    first = tmp_path / "disk" / "first"
    second = tmp_path / "disk" / "second"
    first.mkdir(parents=True)
    second.mkdir(parents=True)
    (first / "deleted.jpg").write_bytes(b"delete")
    (first / "renamed-old.jpg").write_bytes(b"rename")
    (second / "deleted.jpg").write_bytes(b"keep")
    catalog = InventoryCatalog(tmp_path / "catalog.sqlite3")

    run_inventory_scan(catalog, "volume-1", first)
    run_inventory_scan(catalog, "volume-1", second)
    (first / "deleted.jpg").unlink()
    (first / "renamed-old.jpg").rename(first / "renamed-new.jpg")
    run_inventory_scan(catalog, "volume-1", first)

    with catalog.session() as session:
        first_rows = session.scalars(
            select(MediaFileRecord).where(MediaFileRecord.root_id == (
                select(MediaFileRecord.root_id).where(MediaFileRecord.relative_path == "renamed-old.jpg").scalar_subquery()
            ))
        ).all()
        statuses = {row.relative_path: row.file_status for row in first_rows}
        assert statuses == {
            "deleted.jpg": "missing",
            "renamed-old.jpg": "missing",
            "renamed-new.jpg": "present",
        }
        second_row = session.scalar(
            select(MediaFileRecord).where(
                MediaFileRecord.relative_path == "deleted.jpg",
                MediaFileRecord.root_id != first_rows[0].root_id,
            )
        )
        assert second_row is not None
        assert second_row.file_status == "present"


def test_failed_scan_does_not_mark_previous_files_missing(tmp_path: Path, monkeypatch) -> None:
    from photo_archive.application.scan import service
    from photo_archive.infrastructure.filesystem.scanner import ScanIncompleteError

    root = tmp_path / "disk"
    root.mkdir()
    photo = root / "photo.jpg"
    photo.write_bytes(b"keep")
    catalog = InventoryCatalog(tmp_path / "catalog.sqlite3")
    run_inventory_scan(catalog, "volume-1", root)
    photo.unlink()

    class FailingScanner:
        def scan(self, *args, **kwargs):
            raise ScanIncompleteError("permission denied")
            yield

    monkeypatch.setattr(service, "ReadOnlyFilesystemScanner", FailingScanner)
    import pytest
    with pytest.raises(ScanIncompleteError):
        run_inventory_scan(catalog, FailingScanner(), "volume-1", root)

    with catalog.session() as session:
        row = session.scalar(select(MediaFileRecord))
        assert row is not None and row.file_status == "present"

def test_fresh_catalog_is_initialized_by_alembic(tmp_path: Path) -> None:
    from sqlalchemy import inspect

    catalog = InventoryCatalog(tmp_path / "fresh.sqlite3")

    assert "alembic_version" in inspect(catalog.engine).get_table_names()
    assert set(inspect(catalog.engine).get_table_names()) >= {"volumes", "media_files"}


def test_existing_legacy_catalog_is_stamped_without_losing_data(tmp_path: Path) -> None:
    from datetime import UTC, datetime

    from sqlalchemy import create_engine, inspect, select

    from photo_archive.infrastructure.database.catalog import Base, VolumeRecord

    database_path = tmp_path / "legacy.sqlite3"
    engine = create_engine(f"sqlite:///{database_path}")
    Base.metadata.create_all(engine)
    with engine.begin() as connection:
        connection.execute(
            VolumeRecord.__table__.insert().values(
                id="legacy-volume",
                volume_name="Legacy disk",
                mount_path_last_seen="/archive",
                status="online",
                first_seen_at=datetime.now(UTC),
                last_seen_at=datetime.now(UTC),
            )
        )
    engine.dispose()

    catalog = InventoryCatalog(database_path)

    with catalog.session() as session:
        volume = session.scalar(select(VolumeRecord).where(VolumeRecord.id == "legacy-volume"))
        assert volume is not None
        assert volume.volume_name == "Legacy disk"
    assert "alembic_version" in inspect(catalog.engine).get_table_names()


def test_unknown_partial_catalog_is_not_modified(tmp_path: Path) -> None:
    import pytest
    from sqlalchemy import create_engine, inspect, text

    from photo_archive.infrastructure.database.schema import upgrade_schema

    database_path = tmp_path / "partial.sqlite3"
    engine = create_engine(f"sqlite:///{database_path}")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE unrelated (id INTEGER PRIMARY KEY)"))

    with pytest.raises(RuntimeError, match="incomplete or unknown"):
        upgrade_schema(engine)

    assert inspect(engine).get_table_names() == ["unrelated"]
    engine.dispose()
