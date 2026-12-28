"""Pure presentation helpers for the local inventory dashboard."""

from __future__ import annotations

import csv
import io
from pathlib import Path


def default_catalog_path() -> Path:
    """Return a per-user application-data location, not a source-volume path."""
    return Path.home() / "Library" / "Application Support" / "Photo Archive Manager" / "catalog.sqlite3"


def validate_scan_root(raw_path: str) -> Path:
    """Validate an explicitly entered, currently mounted scan directory."""
    if not raw_path.strip():
        raise ValueError("Enter the path of a mounted volume or folder.")
    root = Path(raw_path).expanduser()
    if root.is_symlink():
        raise ValueError("The scan root must not be a symbolic link.")
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"The selected scan root is unavailable: {root}")
    return root.resolve(strict=True)


def inventory_csv(rows: list[dict[str, object]]) -> bytes:
    """Serialize catalog rows as UTF-8 CSV with a stable column order."""
    columns = [
        "volume_id", "relative_path", "filename", "extension", "media_kind",
        "format_family", "size_bytes", "mtime_ns", "original_capture_datetime", "capture_datetime",
    ]
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=columns, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue().encode("utf-8-sig")
