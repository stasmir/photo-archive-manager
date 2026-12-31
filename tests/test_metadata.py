from pathlib import Path

from PIL import Image

from photo_archive.application.metadata.service import (

    MediaMetadataRecord,
    extract_volume_metadata,
)
from photo_archive.application.scan.service import run_inventory_scan
from photo_archive.infrastructure.filesystem.scanner import ReadOnlyFilesystemScanner
from photo_archive.infrastructure.database.catalog import InventoryCatalog, MediaFileRecord
from photo_archive.infrastructure.metadata.exif_reader import extract_capture_metadata


def _write_jpeg(path: Path, *, capture_date: str | None = None) -> None:
    image = Image.new("RGB", (2, 2))
    exif = Image.Exif()
    if capture_date is not None:
        exif[36867] = capture_date
    image.save(path, exif=exif)


def test_extracts_original_capture_date_from_jpeg(tmp_path: Path, monkeypatch) -> None:
    photo = tmp_path / "photo.jpg"
    photo.write_bytes(b"synthetic image bytes")
    import photo_archive.infrastructure.metadata.exif_reader as reader
    monkeypatch.setattr(reader.exifread, "process_file", lambda *_a, **_k: {"EXIF DateTimeOriginal": "2024:08:15 12:34:56"})

    result = extract_capture_metadata(photo)

    assert result.status == "found"
    assert result.capture_datetime == "2024-08-15T12:34:56"
    assert result.source_tag == "EXIF DateTimeOriginal"


def test_reads_tiff_metadata_from_nef_extension(tmp_path: Path) -> None:
    photo = tmp_path / "NIKON_0001.NEF"
    image = Image.new("RGB", (2, 2))
    exif = Image.Exif()
    exif[306] = "2019:06:07 08:09:10"
    image.save(photo, format="TIFF", exif=exif)

    result = extract_capture_metadata(photo)

    assert result.status == "found"
    assert result.capture_datetime == "2019-06-07T08:09:10"
    assert result.source_tag == "Image DateTime"


def test_missing_capture_date_is_not_replaced_with_file_mtime(tmp_path: Path) -> None:
    photo = tmp_path / "no-date.jpg"
    _write_jpeg(photo)

    result = extract_capture_metadata(photo)

    assert result.status == "not_found"
    assert result.capture_datetime is None


def test_corrupt_image_returns_error_without_raising(tmp_path: Path) -> None:
    photo = tmp_path / "broken.nef"
    photo.write_bytes(b"not a valid TIFF or NEF file")

    result = extract_capture_metadata(photo)

    assert result.status == "not_found"
    assert result.capture_datetime is None


def test_metadata_is_persisted_for_catalogued_files(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "disk"
    root.mkdir()
    _write_jpeg(root / "dated.jpg", capture_date="2020:01:02 03:04:05")
    _write_jpeg(root / "undated.jpg")
    catalog = InventoryCatalog(tmp_path / "catalog.sqlite3")
    run_inventory_scan(catalog, ReadOnlyFilesystemScanner(), "disk-1", root)

    import photo_archive.application.metadata.service as metadata_service
    from photo_archive.infrastructure.metadata.exif_reader import CaptureMetadata
    monkeypatch.setattr(metadata_service, "extract_capture_metadata", lambda path: CaptureMetadata(status="found", capture_datetime="2020-01-02T03:04:05", source_tag="EXIF DateTimeOriginal") if path.name == "dated.jpg" else CaptureMetadata(status="not_found"))
    processed = extract_volume_metadata(catalog, "disk-1")

    assert processed == 2
    with catalog.session() as session:
        rows = session.query(MediaMetadataRecord).all()
    assert {row.status for row in rows} == {"found", "not_found"}
    assert "2020-01-02T03:04:05" in {row.capture_datetime for row in rows}


def test_metadata_error_for_one_file_does_not_stop_remaining_files(
    tmp_path: Path, monkeypatch
) -> None:
    root = tmp_path / "disk"
    root.mkdir()
    _write_jpeg(root / "broken.jpg")
    _write_jpeg(root / "healthy.jpg")
    catalog = InventoryCatalog(tmp_path / "catalog.sqlite3")
    run_inventory_scan(catalog, ReadOnlyFilesystemScanner(), "disk-1", root)

    import photo_archive.application.metadata.service as metadata_service
    from photo_archive.infrastructure.metadata.exif_reader import CaptureMetadata

    def fake_extract(path: Path) -> CaptureMetadata:
        if path.name == "broken.jpg":
            return CaptureMetadata(status="error", error="simulated unreadable file")
        return CaptureMetadata(
            status="found",
            capture_datetime="2024-08-15T12:00:00",
            source_tag="EXIF DateTimeOriginal",
        )

    monkeypatch.setattr(metadata_service, "extract_capture_metadata", fake_extract)
    processed = extract_volume_metadata(catalog, "disk-1")

    assert processed == 2
    with catalog.session() as session:
        rows = {
            media.filename: metadata
            for metadata, media in session.query(
                MediaMetadataRecord, MediaFileRecord
            ).join(
                MediaFileRecord,
                MediaFileRecord.id == MediaMetadataRecord.media_file_id,
            ).all()
        }
    assert rows["broken.jpg"].status == "error"
    assert rows["healthy.jpg"].status == "found"



def test_extracts_camera_make_model_and_body_serial_number(tmp_path: Path, monkeypatch) -> None:
    photo = tmp_path / "camera.jpg"
    photo.write_bytes(b"synthetic image bytes")
    import photo_archive.infrastructure.metadata.exif_reader as reader

    monkeypatch.setattr(
        reader.exifread,
        "process_file",
        lambda *_a, **_k: {
            "Image Make": "NIKON CORPORATION",
            "Image Model": "NIKON D300",
            "EXIF BodySerialNumber": "D300-SERIAL-123",
            "EXIF DateTimeOriginal": "2024:08:15 12:34:56",
        },
    )

    result = extract_capture_metadata(photo)

    assert result.camera_make == "NIKON CORPORATION"
    assert result.camera_model == "NIKON D300"
    assert result.camera_serial_number == "D300-SERIAL-123"
    assert result.capture_datetime == "2024-08-15T12:34:56"


def test_camera_metadata_is_persisted_separately(tmp_path: Path, monkeypatch) -> None:
    from photo_archive.application.metadata.service import MediaCameraMetadataRecord
    from photo_archive.infrastructure.metadata.exif_reader import CaptureMetadata

    root = tmp_path / "disk"
    root.mkdir()
    _write_jpeg(root / "camera.jpg")
    catalog = InventoryCatalog(tmp_path / "catalog.sqlite3")
    run_inventory_scan(catalog, ReadOnlyFilesystemScanner(), "disk-1", root)

    monkeypatch.setattr(
        "photo_archive.application.metadata.service.extract_capture_metadata",
        lambda _path: CaptureMetadata(
            status="not_found",
            camera_make="NIKON CORPORATION",
            camera_model="NIKON D300",
            camera_serial_number="D300-SERIAL-123",
        ),
    )

    assert extract_volume_metadata(catalog, "disk-1") == 1
    with catalog.session() as session:
        record = session.query(MediaCameraMetadataRecord).one()

    assert record.camera_make == "NIKON CORPORATION"
    assert record.camera_model == "NIKON D300"
    assert record.camera_serial_number == "D300-SERIAL-123"
