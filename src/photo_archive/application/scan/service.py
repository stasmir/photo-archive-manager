"""Application service coordinating safe scans and catalog persistence."""

from __future__ import annotations

from pathlib import Path

from photo_archive.application.scan.ports import ScanCatalog, VolumeScanner


def run_inventory_scan(
    catalog: ScanCatalog,
    scanner: VolumeScanner,
    volume_id: str,
    root: Path,
    *,
    volume_name: str = "",
) -> str:
    """Run an inventory scan using injected persistence and filesystem ports.

    The root is validated before a job is created. A missing/unmounted root
    therefore cannot be interpreted as an empty volume.
    """
    root = root.expanduser().resolve(strict=False)
    if not root.is_dir():
        raise FileNotFoundError(f"Scan root is unavailable: {root}")
    catalog.register_volume(volume_id, root, volume_name)
    job = catalog.start_or_resume_job(volume_id, root)
    try:
        for candidate in scanner.scan(volume_id, root):
            catalog.save_candidate(job.id, candidate)
        catalog.finish_job(job.id)
    except Exception as exc:
        catalog.finish_job(job.id, error=f"{type(exc).__name__}: {exc}")
        raise
    return job.id
