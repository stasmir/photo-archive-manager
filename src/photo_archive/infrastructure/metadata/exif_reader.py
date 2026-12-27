"""Read capture timestamps from image metadata without modifying source files."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import exifread


@dataclass(frozen=True, slots=True)
class CaptureMetadata:
    """Capture-date observation from an image file."""

    status: str
    capture_datetime: str | None = None
    source_tag: str | None = None
    error: str | None = None


DATE_TAGS = (
    "EXIF DateTimeOriginal",
    "EXIF DateTimeDigitized",
    "Image DateTime",
)


def extract_capture_metadata(path: Path) -> CaptureMetadata:
    """Extract the best available embedded capture timestamp.

    The original EXIF string is retained. Filesystem timestamps are deliberately
    not used as a fallback.
    """
    try:
        with path.open("rb") as image_file:
            tags = exifread.process_file(
                image_file,
                details=False,
                strict=False,
                stop_tag="UNDEFINED",
            )
    except (OSError, ValueError, TypeError) as exc:
        return CaptureMetadata(status="error", error=f"{type(exc).__name__}: {exc}")

    for tag_name in DATE_TAGS:
        value = tags.get(tag_name)
        if value is None:
            continue
        raw_value = str(value).strip()
        try:
            parsed = datetime.strptime(raw_value[:19], "%Y:%m:%d %H:%M:%S")
        except ValueError:
            return CaptureMetadata(
                status="invalid_date",
                capture_datetime=raw_value,
                source_tag=tag_name,
                error="Embedded capture timestamp has an unsupported format.",
            )
        return CaptureMetadata(
            status="found",
            capture_datetime=parsed.isoformat(timespec="seconds"),
            source_tag=tag_name,
        )

    return CaptureMetadata(status="not_found")
