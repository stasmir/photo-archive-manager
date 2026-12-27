from pathlib import Path

from photo_archive.application.scan.service import run_inventory_scan
from photo_archive.infrastructure.database.catalog import InventoryCatalog


def test_scan_persists_and_rescan_updates_without_duplicate_rows(tmp_path: Path) -> None:
    root = tmp_path / "disk"
    root.mkdir()
    photo = root / "photo.jpg"
    photo.write_bytes(b"first")
    catalog = InventoryCatalog(tmp_path / "catalog.sqlite3")

    first_job = run_inventory_scan(catalog, "volume-1", root, volume_name="Test disk")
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

    run_inventory_scan(catalog, "volume-1", root)

    assert [row["filename"] for row in catalog.export_rows("volume-1")] == ["actual.jpg"]
