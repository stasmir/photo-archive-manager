from pathlib import Path

from PIL import Image

from photo_archive.application.health.archive import build_archive_health_report
from photo_archive.application.scan.service import run_inventory_scan
from photo_archive.infrastructure.database.catalog import (
from photo_archive.infrastructure.filesystem.scanner import ReadOnlyFilesystemScanner

    InventoryCatalog,
    MediaFileRecord,
)


def test_archive_health_report_preserves_offline_volume_inventory(tmp_path: Path) -> None:
    root = tmp_path / "disk"
    root.mkdir()
    Image.new("RGB", (4, 4)).save(root / "photo.jpg")
    catalog = InventoryCatalog(tmp_path / "catalog.sqlite3")
    run_inventory_scan(catalog, ReadOnlyFilesystemScanner(), "disk-1", root, volume_name="Photo disk")

    # Simulate disconnection: the last-known mount path disappears.
    disconnected = tmp_path / "disk-disconnected"
    root.rename(disconnected)
    with catalog.session() as session, session.begin():
        media = session.query(MediaFileRecord).one()
        media.file_status = "missing"

    report = build_archive_health_report(catalog)

    assert report.total_files == 1
    assert report.total_bytes > 0
    assert report.offline_volumes == 1
    assert report.missing_files == 1
    assert len(report.volumes) == 1
    volume = report.volumes[0]
    assert volume.volume_id == "disk-1"
    assert volume.name == "Photo disk"
    assert volume.mounted is False
    assert volume.file_count == 1
    assert volume.missing_count == 1
    assert volume.filesystem_total_bytes is None
    assert volume.filesystem_free_bytes is None
    assert volume.filesystem_used_percent is None


def test_archive_health_report_counts_hash_coverage_and_failed_scans(
    tmp_path: Path,
) -> None:
    root = tmp_path / "disk"
    root.mkdir()
    Image.new("RGB", (4, 4)).save(root / "photo.jpg")
    catalog = InventoryCatalog(tmp_path / "catalog.sqlite3")
    run_inventory_scan(catalog, ReadOnlyFilesystemScanner(), "disk-1", root)

    job = catalog.start_or_resume_job("disk-1", root)
    catalog.finish_job(job.id, error="synthetic scan failure")

    report = build_archive_health_report(catalog)

    assert report.total_files == 1
    assert report.files_without_hash == 1
    assert report.hash_errors == 0
    assert report.failed_scans == 1
    volume = report.volumes[0]
    assert volume.hash_missing_count == 1
    assert volume.failed_scan_count == 1
    assert volume.latest_scan_status == "failed"



def test_archive_health_reports_capacity_only_for_mounted_filesystems(
    tmp_path: Path,
) -> None:
    root = tmp_path / "disk"
    root.mkdir()
    Image.new("RGB", (4, 4)).save(root / "photo.jpg")
    catalog = InventoryCatalog(tmp_path / "catalog.sqlite3")
    run_inventory_scan(catalog, ReadOnlyFilesystemScanner(), "disk-1", root)

    report = build_archive_health_report(catalog)

    volume = report.volumes[0]
    assert volume.mounted is True
    assert volume.filesystem_total_bytes is not None
    assert volume.filesystem_total_bytes > 0
    assert volume.filesystem_free_bytes is not None
    assert 0 <= volume.filesystem_free_bytes <= volume.filesystem_total_bytes
    assert volume.filesystem_used_percent is not None
    assert 0 <= volume.filesystem_used_percent <= 100
