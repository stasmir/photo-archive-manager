import sqlite3
from pathlib import Path

from PIL import Image

from photo_archive.application.backup.verification import verify_volume
from photo_archive.application.duplicates.service import hash_volume
from photo_archive.application.scan.service import run_inventory_scan
from photo_archive.infrastructure.filesystem.scanner import ReadOnlyFilesystemScanner
from photo_archive.infrastructure.database.backup import backup_catalog, check_catalog_integrity
from photo_archive.infrastructure.database.catalog import InventoryCatalog


def test_catalog_backup_is_restorable_and_passes_integrity_check(tmp_path: Path) -> None:
    root = tmp_path / "disk"
    root.mkdir()
    Image.new("RGB", (3, 3)).save(root / "photo.jpg")
    catalog = InventoryCatalog(tmp_path / "catalog.sqlite3")
    run_inventory_scan(catalog, ReadOnlyFilesystemScanner(), "disk-1", root)

    result = backup_catalog(catalog, tmp_path / "backups" / "catalog.sqlite3")

    assert result.size_bytes > 0
    assert len(result.sha256) == 64
    assert check_catalog_integrity(result.path) == "ok"
    with sqlite3.connect(result.path) as connection:
        count = connection.execute("SELECT COUNT(*) FROM media_files").fetchone()[0]
    assert count == 1


def test_backup_refuses_to_overwrite_live_catalog(tmp_path: Path) -> None:
    catalog = InventoryCatalog(tmp_path / "catalog.sqlite3")

    try:
        backup_catalog(catalog, tmp_path / "catalog.sqlite3")
    except ValueError as exc:
        assert "differ" in str(exc)
    else:
        raise AssertionError("Expected same-file backup to be rejected")


def test_verify_volume_checks_existing_sha256_baseline(tmp_path: Path) -> None:
    root = tmp_path / "disk"
    root.mkdir()
    Image.new("RGB", (3, 3)).save(root / "photo.jpg")
    catalog = InventoryCatalog(tmp_path / "catalog.sqlite3")
    run_inventory_scan(catalog, ReadOnlyFilesystemScanner(), "disk-1", root)
    hash_volume(catalog, "disk-1")

    report = verify_volume(catalog, "disk-1")

    assert report.checked == 1
    assert report.verified == 1
    assert report.issues == ()


def test_verify_volume_reports_missing_hash_baseline(tmp_path: Path) -> None:
    root = tmp_path / "disk"
    root.mkdir()
    Image.new("RGB", (3, 3)).save(root / "photo.jpg")
    catalog = InventoryCatalog(tmp_path / "catalog.sqlite3")
    run_inventory_scan(catalog, ReadOnlyFilesystemScanner(), "disk-1", root)

    report = verify_volume(catalog, "disk-1")

    assert report.checked == 0
    assert report.verified == 0
    assert report.issues[0].status == "missing_baseline"
