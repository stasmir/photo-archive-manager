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



def test_incomplete_scan_is_recorded_as_failed(
    tmp_path: Path, monkeypatch
) -> None:
    from sqlalchemy import select

    from photo_archive.application.scan import service
    from photo_archive.infrastructure.database.catalog import ScanJobRecord
    from photo_archive.infrastructure.filesystem.scanner import ScanIncompleteError

    root = tmp_path / "disk"
    root.mkdir()
    catalog = InventoryCatalog(tmp_path / "catalog.sqlite3")

    class FailingScanner:
        def scan(self, *args, **kwargs):
            raise ScanIncompleteError("permission denied")
            yield  # pragma: no cover - make this a generator

    monkeypatch.setattr(service, "ReadOnlyFilesystemScanner", FailingScanner)

    import pytest

    with pytest.raises(ScanIncompleteError, match="permission denied"):
        service.run_inventory_scan(catalog, "volume-1", root)

    with catalog.session() as session:
        job = session.scalar(select(ScanJobRecord))
        assert job is not None
        assert job.status == "failed"
        assert job.completed_at is None
        assert "ScanIncompleteError" in (job.error_summary or "")
