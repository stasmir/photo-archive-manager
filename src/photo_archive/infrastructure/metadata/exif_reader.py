"""Read capture and camera metadata without modifying source files."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import exifread


@dataclass(frozen=True, slots=True)
class CaptureMetadata:
    """Capture-date and camera identity observations from an image file."""

    status: str
    capture_datetime: str | None = None
    source_tag: str | None = None
    error: str | None = None
    camera_make: str | None = None
    camera_model: str | None = None
    camera_serial_number: str | None = None


DATE_TAGS = (
    "EXIF DateTimeOriginal",
    "EXIF DateTimeDigitized",
    "Image DateTime",
)

MAKE_TAGS = ("Image Make", "EXIF Make")
MODEL_TAGS = ("Image Model", "EXIF Model")
SERIAL_TAGS = (
    "EXIF BodySerialNumber",
    "EXIF SerialNumber",
    "MakerNote SerialNumber",
    "MakerNote Nikon3 SerialNumber",
)


def _tag_value(tags: dict, names: tuple[str, ...]) -> str | None:
    for name in names:
        value = tags.get(name)
        if value is not None:
            text = str(value).strip().strip("\x00").strip()
            if text:
                return text
    return None


def extract_capture_metadata(path: Path) -> CaptureMetadata:
    """Extract capture timestamp and camera identity fields from embedded metadata.

    Filesystem timestamps are never used as a capture-date fallback. Camera serial
    numbers are returned to the caller for controlled persistence, not logging.
    """
    try:
        with path.open("rb") as image_file:
            tags = exifread.process_file(
                image_file,
                details=True,
                strict=False,
                stop_tag="UNDEFINED",
            )
    except (OSError, ValueError, TypeError) as exc:
        return CaptureMetadata(status="error", error=f"{type(exc).__name__}: {exc}")

    camera_make = _tag_value(tags, MAKE_TAGS)
    camera_model = _tag_value(tags, MODEL_TAGS)
    camera_serial_number = _tag_value(tags, SERIAL_TAGS)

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
                camera_make=camera_make,
                camera_model=camera_model,
                camera_serial_number=camera_serial_number,
            )
        return CaptureMetadata(
            status="found",
            capture_datetime=parsed.isoformat(timespec="seconds"),
            source_tag=tag_name,
            camera_make=camera_make,
            camera_model=camera_model,
            camera_serial_number=camera_serial_number,
        )

    return CaptureMetadata(
        status="not_found",
        camera_make=camera_make,
        camera_model=camera_model,
        camera_serial_number=camera_serial_number,
    )
