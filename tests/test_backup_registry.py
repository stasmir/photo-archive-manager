from __future__ import annotations

import shutil
from pathlib import Path

from PIL import Image

from photo_archive.application.backup.registry import (

    register_backup_set,
    verify_backup_set,
)
from photo_archive.application.duplicates.service import hash_volume
from photo_archive.application.scan.service import run_inventory_scan
from photo_archive.infrastructure.filesystem.scanner import ReadOnlyFilesystemScanner
from photo_archive.infrastructure.database.catalog import InventoryCatalog


def _scanned_source(tmp_path: Path) -> tuple[InventoryCatalog, Path]:
    source = tmp_path / "source"
    source.mkdir()
    Image.new("RGB", (8, 8), (30, 90, 140)).save(source / "photo.jpg")
    (source / "nested").mkdir()
    Image.new("RGB", (9, 9), (140, 90, 30)).save(source / "nested" / "second.jpg")
    catalog = InventoryCatalog(tmp_path / "catalog.sqlite3")
    run_inventory_scan(catalog, ReadOnlyFilesystemScanner(), "source-disk", source, volume_name="Photo archive")
    hash_volume(catalog, "source-disk")
    return catalog, source


def test_backup_registry_verifies_mirrored_files_by_sha256(tmp_path: Path) -> None:
    catalog, source = _scanned_source(tmp_path)
    backup_root = tmp_path / "backup"
    shutil.copytree(source, backup_root)

    backup_set = register_backup_set(
        catalog, "source-disk", backup_root, name="External backup"
    )
    result = verify_backup_set(catalog, backup_set.id)

    assert result.checked == 2
    assert result.verified == 2
    assert result.missing == 0
    assert result.mismatched == 0
    assert result.missing_baseline == 0
    assert result.errors == 0


def test_backup_registry_reports_missing_and_mismatched_copies(tmp_path: Path) -> None:
    catalog, source = _scanned_source(tmp_path)
    backup_root = tmp_path / "backup"
    backup_root.mkdir()
    shutil.copy2(source / "photo.jpg", backup_root / "photo.jpg")
    (backup_root / "nested").mkdir()
    (backup_root / "nested" / "second.jpg").write_text("wrong contents", encoding="utf-8")

    backup_set = register_backup_set(catalog, "source-disk", backup_root)
    result = verify_backup_set(catalog, backup_set.id)

    assert result.checked == 2
    assert result.verified == 1
    assert result.mismatched == 1
    assert result.missing == 0


def test_backup_registry_reports_missing_backup_copies(tmp_path: Path) -> None:
    catalog, _source = _scanned_source(tmp_path)
    backup_root = tmp_path / "backup"
    backup_root.mkdir()
    backup_set = register_backup_set(catalog, "source-disk", backup_root)

    result = verify_backup_set(catalog, backup_set.id)

    assert result.missing == 2
    assert result.verified == 0
    assert result.mismatched == 0


def test_backup_registry_refuses_source_overlap(tmp_path: Path) -> None:
    catalog, source = _scanned_source(tmp_path)

    try:
        register_backup_set(catalog, "source-disk", source / "backup")
    except ValueError as exc:
        assert "overlap" in str(exc)
    else:
        raise AssertionError("Expected overlapping backup root to be rejected")



def test_backup_registry_distinguishes_missing_source_hash_baseline(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source"
    source.mkdir()
    Image.new("RGB", (4, 4)).save(source / "photo.jpg")
    catalog = InventoryCatalog(tmp_path / "catalog.sqlite3")
    run_inventory_scan(catalog, ReadOnlyFilesystemScanner(), "source-disk", source)
    backup_root = tmp_path / "backup"
    shutil.copytree(source, backup_root)
    backup_set = register_backup_set(catalog, "source-disk", backup_root)

    result = verify_backup_set(catalog, backup_set.id)

    assert result.checked == 0
    assert result.verified == 0
    assert result.missing_baseline == 1
    assert result.missing == 0
