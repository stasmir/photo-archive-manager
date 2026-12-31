from pathlib import Path

from PIL import Image

from photo_archive.application.metadata.service import extract_volume_metadata
from photo_archive.application.scan.service import run_inventory_scan
from photo_archive.application.timestamp_correction.service import (
from photo_archive.infrastructure.filesystem.scanner import ReadOnlyFilesystemScanner

    apply_timestamp_correction,
    corrected_timestamp_for_file,
    disable_timestamp_correction,
    preview_timestamp_correction,
    update_timestamp_correction_offset,
)
from photo_archive.infrastructure.database.catalog import InventoryCatalog, MediaFileRecord
from photo_archive.infrastructure.metadata.exif_reader import CaptureMetadata


def _jpeg(path: Path) -> None:
    Image.new("RGB", (2, 2)).save(path)


def test_scoped_timestamp_correction_preview_apply_and_undo(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "disk"
    folder = root / "002"
    folder.mkdir(parents=True)
    for name in ("ART_2632.JPG", "ART_2779.JPG", "ART_2780.JPG"):
        _jpeg(folder / name)

    catalog = InventoryCatalog(tmp_path / "catalog.sqlite3")
    run_inventory_scan(catalog, ReadOnlyFilesystemScanner(), "disk-1", root)

    def fake_extract(path: Path) -> CaptureMetadata:
        number = int(path.stem.split("_")[1])
        return CaptureMetadata(
            status="found",
            capture_datetime=f"2025-11-{(number % 27) + 1:02d}T10:00:00",
            source_tag="EXIF DateTimeOriginal",
            camera_make="NIKON CORPORATION",
            camera_model="NIKON D300",
            camera_serial_number="TEST-SERIAL",
        )

    monkeypatch.setattr(
        "photo_archive.application.metadata.service.extract_capture_metadata",
        fake_extract,
    )
    assert extract_volume_metadata(catalog, "disk-1") == 3

    preview = preview_timestamp_correction(
        catalog,
        volume_id="disk-1",
        folder_prefix="002",
        filename_prefix="ART_",
        start_number=2632,
        end_number=2779,
        offset_seconds=7 * 3600 + 37 * 60,
        camera_serial_number="TEST-SERIAL",
    )
    assert len(preview.candidates) == 2
    assert not preview.conflicts
    assert all(item.corrected_timestamp.endswith("17:37:00") for item in preview.candidates)

    rule_id = apply_timestamp_correction(
        catalog,
        name="D300 folder 002",
        volume_id="disk-1",
        folder_prefix="002",
        filename_prefix="ART_",
        start_number=2632,
        end_number=2779,
        offset_seconds=7 * 3600 + 37 * 60,
        camera_make="NIKON CORPORATION",
        camera_model="NIKON D300",
        camera_serial_number="TEST-SERIAL",
    )

    with catalog.session() as session:
        records = {
            row.filename: row.id
            for row in session.query(MediaFileRecord).all()
        }

    assert corrected_timestamp_for_file(catalog, records["ART_2632.JPG"]).endswith("17:37:00")
    assert corrected_timestamp_for_file(catalog, records["ART_2780.JPG"]).endswith("10:00:00")

    # Add a calendar-date shift while preserving the existing +07:37 time correction.
    update_timestamp_correction_offset(
        catalog, rule_id, 34 * 86400 + 7 * 3600 + 37 * 60
    )
    corrected = corrected_timestamp_for_file(catalog, records["ART_2632.JPG"])
    assert corrected is not None
    assert corrected.endswith("17:37:00")
    assert corrected[:10] == "2025-12-18"  # ART_2632's synthetic original date is 2025-11-14.

    disable_timestamp_correction(catalog, rule_id)
    assert corrected_timestamp_for_file(catalog, records["ART_2632.JPG"]).endswith("10:00:00")
