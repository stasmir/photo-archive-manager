from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from pathlib import Path

from photo_archive.application.metadata.service import (
    MediaCameraMetadataRecord,
    MediaMetadataRecord,
)
from photo_archive.application.metadata_export.service import (
    MetadataExportFileRecord,
    MetadataExportJobRecord,
    plan_corrected_metadata_export,
)
from photo_archive.application.timestamp_correction.service import apply_timestamp_correction
from photo_archive.infrastructure.database.catalog import (
    InventoryCatalog,
    MediaFileRecord,
    MediaHashRecord,
    VolumeRecord,
)


def _catalog_with_corrected_photo(tmp_path: Path) -> tuple[InventoryCatalog, Path, bytes]:
    source = tmp_path / "source"
    folder = source / "002"
    folder.mkdir(parents=True)
    payload = b"jpeg fixture bytes"
    photo = folder / "ART_0001.JPG"
    photo.write_bytes(payload)
    stat = photo.stat()
    now = datetime.now(UTC)
    catalog = InventoryCatalog(tmp_path / "catalog.sqlite3")

    with catalog.session() as session, session.begin():
        session.add(
            VolumeRecord(
                id="disk-1",
                volume_name="Test disk",
                mount_path_last_seen=str(source),
                status="online",
                first_seen_at=now,
                last_seen_at=now,
            )
        )
        media = MediaFileRecord(
            volume_id="disk-1",
            relative_path="002/ART_0001.JPG",
            filename="ART_0001.JPG",
            extension=".jpg",
            media_kind="image",
            format_family="image",
            size_bytes=stat.st_size,
            mtime_ns=stat.st_mtime_ns,
            first_seen_at=now,
            last_scanned_at=now,
            file_status="present",
        )
        session.add(media)
        session.flush()
        session.add(
            MediaHashRecord(
                media_file_id=media.id,
                sha256=hashlib.sha256(payload).hexdigest(),
                size_bytes=stat.st_size,
                mtime_ns=stat.st_mtime_ns,
                status="hashed",
                error=None,
                hashed_at=now,
            )
        )
        session.add(
            MediaMetadataRecord(
                media_file_id=media.id,
                status="found",
                capture_datetime="2025-11-14T10:00:00",
                source_tag="EXIF DateTimeOriginal",
                error=None,
                extracted_at=now,
            )
        )
        session.add(
            MediaCameraMetadataRecord(
                media_file_id=media.id,
                camera_make="NIKON CORPORATION",
                camera_model="NIKON D300",
                camera_serial_number="TEST-SERIAL",
                extracted_at=now,
            )
        )

    apply_timestamp_correction(
        catalog,
        name="Test camera offset",
        volume_id="disk-1",
        folder_prefix="002",
        filename_prefix="ART_",
        start_number=1,
        end_number=1,
        offset_seconds=3600,
        camera_make="NIKON CORPORATION",
        camera_model="NIKON D300",
        camera_serial_number="TEST-SERIAL",
    )
    return catalog, source, payload


def test_export_plan_is_dry_run_and_persists_journal(tmp_path: Path) -> None:
    catalog, source, payload = _catalog_with_corrected_photo(tmp_path)
    destination = tmp_path / "export"

    plan = plan_corrected_metadata_export(catalog, "disk-1", destination)

    assert plan.ready
    assert plan.total_bytes == len(payload)
    assert not destination.exists()
    assert (source / "002/ART_0001.JPG").read_bytes() == payload
    assert plan.items[0].original_timestamp == "2025-11-14T10:00:00"
    assert plan.items[0].corrected_timestamp == "2025-11-14T11:00:00"
    assert plan.items[0].status == "ready"

    with catalog.session() as session:
        job = session.get(MetadataExportJobRecord, plan.job_id)
        entry = session.query(MetadataExportFileRecord).filter_by(job_id=plan.job_id).one()
        assert job is not None
        assert job.status == "planned"
        assert entry.status == "ready"
        assert entry.output_sha256 is None
        assert entry.verification_result is None


def test_export_plan_blocks_existing_destination_without_overwriting(tmp_path: Path) -> None:
    catalog, source, payload = _catalog_with_corrected_photo(tmp_path)
    destination = tmp_path / "export"
    existing = destination / "002/ART_0001.JPG"
    existing.parent.mkdir(parents=True)
    existing.write_bytes(b"keep existing output")

    plan = plan_corrected_metadata_export(catalog, "disk-1", destination)

    assert not plan.ready
    assert plan.items[0].status == "destination_exists"
    assert existing.read_bytes() == b"keep existing output"
    assert (source / "002/ART_0001.JPG").read_bytes() == payload
