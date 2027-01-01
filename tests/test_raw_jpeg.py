from pathlib import Path

from PIL import Image

from photo_archive.application.metadata.service import extract_volume_metadata
from photo_archive.application.raw_jpeg.service import find_raw_jpeg_pairs
from photo_archive.application.scan.service import run_inventory_scan
from photo_archive.infrastructure.database.catalog import InventoryCatalog
from photo_archive.infrastructure.filesystem.scanner import ReadOnlyFilesystemScanner
from photo_archive.infrastructure.metadata.exif_reader import CaptureMetadata


def test_raw_jpeg_pair_requires_matching_capture_metadata(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "disk"
    root.mkdir()
    for name in ("DSC_0001.NEF", "DSC_0001.JPG", "DSC_0002.NEF", "DSC_0002.JPG"):
        Image.new("RGB", (2, 2)).save(root / name, format="JPEG")
    catalog = InventoryCatalog(tmp_path / "catalog.sqlite3")
    run_inventory_scan(catalog, ReadOnlyFilesystemScanner(), "disk-1", root)

    import photo_archive.application.metadata.service as metadata_service

    def fake_extract(path: Path) -> CaptureMetadata:
        stamp = "2024-08-15T12:00:00" if "0001" in path.name else (
            "2024-08-15T12:00:01" if path.suffix.casefold() == ".nef"
            else "2024-08-15T12:00:02"
        )
        return CaptureMetadata(status="found", capture_datetime=stamp)

    monkeypatch.setattr(metadata_service, "extract_capture_metadata", fake_extract)
    extract_volume_metadata(catalog, "disk-1")

    pairs = find_raw_jpeg_pairs(catalog, "disk-1")

    assert len(pairs) == 1
    assert pairs[0].raw_path == "DSC_0001.NEF"
    assert pairs[0].jpeg_path == "DSC_0001.JPG"


def test_raw_jpeg_pair_does_not_match_filename_alone(tmp_path: Path) -> None:
    catalog = InventoryCatalog(tmp_path / "catalog.sqlite3")
    assert find_raw_jpeg_pairs(catalog) == []
