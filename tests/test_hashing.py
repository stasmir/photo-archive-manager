from pathlib import Path

from photo_archive.application.duplicates.service import (

    find_exact_duplicates,
    hash_volume,
)
from photo_archive.application.scan.service import run_inventory_scan
from photo_archive.infrastructure.filesystem.scanner import ReadOnlyFilesystemScanner
from photo_archive.infrastructure.database.catalog import InventoryCatalog
from photo_archive.infrastructure.hashing.sha256 import sha256_file


def test_sha256_is_correct_and_streamed(tmp_path: Path) -> None:
    source = tmp_path / "payload.bin"
    source.write_bytes(b"abc" * 100)

    assert sha256_file(source, chunk_size=7) == (
        "d9f5aeb06abebb3be3f38adec9a2e3b94228d52193be923eb4e24c9b56ee0930"
    )


def test_finds_only_byte_identical_files(tmp_path: Path) -> None:
    root = tmp_path / "disk"
    root.mkdir()
    (root / "copy-a.jpg").write_bytes(b"same bytes")
    (root / "folder").mkdir()
    (root / "folder" / "copy-b.nef").write_bytes(b"same bytes")
    (root / "different.jpg").write_bytes(b"other data")
    catalog = InventoryCatalog(tmp_path / "catalog.sqlite3")
    run_inventory_scan(catalog, ReadOnlyFilesystemScanner(), "disk-1", root)

    summary = hash_volume(catalog, "disk-1")
    groups = find_exact_duplicates(catalog, "disk-1")

    assert summary.processed == 3
    assert len(groups) == 1
    assert {path for _volume, path in groups[0].files} == {
        "copy-a.jpg", "folder/copy-b.nef"
    }


def test_hashing_is_idempotent_and_detects_changed_since_scan(tmp_path: Path) -> None:
    root = tmp_path / "disk"
    root.mkdir()
    photo = root / "photo.jpg"
    photo.write_bytes(b"initial")
    catalog = InventoryCatalog(tmp_path / "catalog.sqlite3")
    run_inventory_scan(catalog, ReadOnlyFilesystemScanner(), "disk-1", root)

    first = hash_volume(catalog, "disk-1")
    second = hash_volume(catalog, "disk-1")
    assert first.processed == 1
    assert second.unchanged == 1

    photo.write_bytes(b"changed and larger")
    changed = hash_volume(catalog, "disk-1")
    assert changed.changed == 1
    assert find_exact_duplicates(catalog, "disk-1") == []


def test_hashing_does_not_modify_source_file(tmp_path: Path) -> None:
    root = tmp_path / "disk"
    root.mkdir()
    photo = root / "photo.jpg"
    photo.write_bytes(b"source bytes")
    before = (photo.read_bytes(), photo.stat().st_mtime_ns)
    catalog = InventoryCatalog(tmp_path / "catalog.sqlite3")
    run_inventory_scan(catalog, ReadOnlyFilesystemScanner(), "disk-1", root)

    hash_volume(catalog, "disk-1")

    assert (photo.read_bytes(), photo.stat().st_mtime_ns) == before
