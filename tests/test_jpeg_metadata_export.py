from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from pathlib import Path

import piexif
import pytest
from PIL import Image
from sqlalchemy import select

from photo_archive.application.metadata.service import (
    MediaCameraMetadataRecord,
    MediaMetadataRecord,
)
from photo_archive.application.metadata_export import jpeg_writer
from photo_archive.application.metadata_export.jpeg_writer import (
    _write_and_verify_jpeg,
    execute_corrected_metadata_export,
)
from photo_archive.application.metadata_export.recovery import (
    recover_corrected_metadata_export,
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


def _jpeg(path: Path) -> bytes:
    Image.new("RGB", (16, 12), (30, 90, 140)).save(path, format="JPEG")
    exif = {
        "0th": {piexif.ImageIFD.DateTime: b"2025:11:14 10:00:00"},
        "Exif": {
            piexif.ExifIFD.DateTimeOriginal: b"2025:11:14 10:00:00",
            piexif.ExifIFD.DateTimeDigitized: b"2025:11:14 10:00:00",
            piexif.ExifIFD.SubSecTimeOriginal: b"123456",
            piexif.ExifIFD.MakerNote: b"synthetic-maker-note-payload",
        },
        "GPS": {},
        "Interop": {},
        "1st": {},
        "thumbnail": None,
    }
    piexif.insert(piexif.dump(exif), str(path))
    return path.read_bytes()


def _catalog_with_corrected_photo(tmp_path: Path) -> tuple[InventoryCatalog, Path, bytes]:
    source = tmp_path / "source"
    folder = source / "002"
    folder.mkdir(parents=True)
    photo = folder / "ART_0001.JPG"
    payload = _jpeg(photo)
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


def test_jpeg_export_requires_approval_and_verifies_copy(tmp_path: Path) -> None:
    catalog, source, original = _catalog_with_corrected_photo(tmp_path)
    destination = tmp_path / "export"
    plan = plan_corrected_metadata_export(catalog, "disk-1", destination)

    with pytest.raises(PermissionError):
        execute_corrected_metadata_export(plan, catalog)
    assert (source / "002/ART_0001.JPG").read_bytes() == original
    assert not destination.exists()

    exported = execute_corrected_metadata_export(plan, catalog, approved=True)
    output = destination / "002/ART_0001.JPG"
    assert exported == (output,)
    assert (source / "002/ART_0001.JPG").read_bytes() == original
    tags = piexif.load(str(output))
    assert tags["Exif"][piexif.ExifIFD.DateTimeOriginal] == b"2025:11:14 11:00:00"
    assert tags["Exif"][piexif.ExifIFD.DateTimeDigitized] == b"2025:11:14 11:00:00"
    assert tags["0th"][piexif.ImageIFD.DateTime] == b"2025:11:14 11:00:00"
    assert tags["Exif"][piexif.ExifIFD.SubSecTimeOriginal] == b"123456"
    assert tags["Exif"][piexif.ExifIFD.MakerNote] == b"synthetic-maker-note-payload"
    assert jpeg_writer._image_content_fingerprint(source / "002/ART_0001.JPG") == (
        jpeg_writer._image_content_fingerprint(output)
    )

    with catalog.session() as session:
        job = session.get(MetadataExportJobRecord, plan.job_id)
        record = session.scalar(
            select(MetadataExportFileRecord).where(
                MetadataExportFileRecord.job_id == plan.job_id
            )
        )
        assert job is not None and job.status == "completed"
        assert record is not None and record.status == "verified"
        assert record.output_sha256 == hashlib.sha256(output.read_bytes()).hexdigest()
        assert record.verification_result is not None
        assert "piexif" in record.verification_result


def test_jpeg_export_never_overwrites_destination(tmp_path: Path) -> None:
    catalog, _source, _original = _catalog_with_corrected_photo(tmp_path)
    destination = tmp_path / "export"
    existing = destination / "002/ART_0001.JPG"
    existing.parent.mkdir(parents=True)
    existing.write_bytes(b"keep me")
    plan = plan_corrected_metadata_export(catalog, "disk-1", destination)

    assert not plan.ready
    with pytest.raises(ValueError):
        execute_corrected_metadata_export(plan, catalog, approved=True)
    assert existing.read_bytes() == b"keep me"


def test_jpeg_export_rejects_source_changed_after_planning(tmp_path: Path) -> None:
    catalog, source, _original = _catalog_with_corrected_photo(tmp_path)
    plan = plan_corrected_metadata_export(catalog, "disk-1", tmp_path / "export")
    photo = source / "002/ART_0001.JPG"
    photo.write_bytes(b"changed")
    with pytest.raises(OSError, match="SHA-256 changed"):
        execute_corrected_metadata_export(plan, catalog, approved=True)
    assert not (tmp_path / "export/002/ART_0001.JPG").exists()


def test_jpeg_export_verification_failure_does_not_publish(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    catalog, _source, _original = _catalog_with_corrected_photo(tmp_path)
    plan = plan_corrected_metadata_export(catalog, "disk-1", tmp_path / "export")
    monkeypatch.setattr(
        jpeg_writer,
        "_write_and_verify_jpeg",
        lambda *_args: (_ for _ in ()).throw(OSError("verification failed")),
    )
    with pytest.raises(OSError, match="verification failed"):
        execute_corrected_metadata_export(plan, catalog, approved=True)
    assert not (tmp_path / "export/002/ART_0001.JPG").exists()



def test_recovery_adopts_published_output_and_resumes_remaining_work(
    tmp_path: Path,
) -> None:
    catalog, source, original = _catalog_with_corrected_photo(tmp_path)
    destination = tmp_path / "export"
    plan = plan_corrected_metadata_export(catalog, "disk-1", destination)
    output = destination / "002/ART_0001.JPG"
    output.parent.mkdir(parents=True)
    _write_and_verify_jpeg(
        source / "002/ART_0001.JPG",
        output,
        "2025-11-14T11:00:00",
    )

    with catalog.session() as session, session.begin():
        job = session.get(MetadataExportJobRecord, plan.job_id)
        record = session.scalar(
            select(MetadataExportFileRecord).where(
                MetadataExportFileRecord.job_id == plan.job_id
            )
        )
        assert job is not None and record is not None
        job.status = "running"

    recovered = recover_corrected_metadata_export(catalog, plan.job_id)

    assert recovered.ready_to_resume is False
    assert recovered.verified_paths == (output,)
    assert recovered.pending_paths == ()
    assert recovered.conflicts == ()
    assert source.joinpath("002/ART_0001.JPG").read_bytes() == original

    with catalog.session() as session:
        job = session.get(MetadataExportJobRecord, plan.job_id)
        assert job is not None and job.status == "completed"
    assert piexif.load(str(output))["Exif"][piexif.ExifIFD.DateTimeOriginal] == (
        b"2025:11:14 11:00:00"
    )


def test_recovery_blocks_unverifiable_destination_without_overwriting(
    tmp_path: Path,
) -> None:
    catalog, _source, _original = _catalog_with_corrected_photo(tmp_path)
    destination = tmp_path / "export"
    plan = plan_corrected_metadata_export(catalog, "disk-1", destination)
    output = destination / "002/ART_0001.JPG"
    output.parent.mkdir(parents=True)
    output.write_bytes(b"someone else's file")

    with catalog.session() as session, session.begin():
        job = session.get(MetadataExportJobRecord, plan.job_id)
        assert job is not None
        job.status = "running"

    recovered = recover_corrected_metadata_export(catalog, plan.job_id)

    assert recovered.ready_to_resume is False
    assert recovered.conflicts == ("002/ART_0001.JPG",)
    assert output.read_bytes() == b"someone else's file"
    with catalog.session() as session:
        job = session.get(MetadataExportJobRecord, plan.job_id)
        assert job is not None and job.status == "recovery_blocked"



def test_recovery_cleans_abandoned_partial_and_allows_resume(tmp_path: Path) -> None:
    catalog, _source, _original = _catalog_with_corrected_photo(tmp_path)
    destination = tmp_path / "export"
    plan = plan_corrected_metadata_export(catalog, "disk-1", destination)
    output = destination / "002/ART_0001.JPG"
    output.parent.mkdir(parents=True)
    partial = output.parent / ".ART_0001.JPG.abandoned.partial"
    partial.write_bytes(b"incomplete output")

    with catalog.session() as session, session.begin():
        job = session.get(MetadataExportJobRecord, plan.job_id)
        assert job is not None
        job.status = "running"

    recovered = recover_corrected_metadata_export(catalog, plan.job_id)

    assert recovered.ready_to_resume is True
    assert recovered.verified_paths == ()
    assert recovered.pending_paths == (output,)
    assert not partial.exists()

    exported = execute_corrected_metadata_export(plan, catalog, approved=True)
    assert exported == (output,)
    assert piexif.load(str(output))["Exif"][piexif.ExifIFD.DateTimeOriginal] == (
        b"2025:11:14 11:00:00"
    )
