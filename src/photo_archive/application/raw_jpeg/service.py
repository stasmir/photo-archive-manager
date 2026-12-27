"""Identify likely RAW/JPEG companion files using independent evidence."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select

from photo_archive.application.metadata.service import MediaMetadataRecord
from photo_archive.infrastructure.database.catalog import (
    InventoryCatalog,
    MediaFileRecord,
    VolumeRecord,
)

RAW_EXTENSIONS = {".nef", ".cr2", ".cr3", ".arw", ".raf", ".orf", ".rw2", ".dng"}
JPEG_EXTENSIONS = {".jpg", ".jpeg"}


@dataclass(frozen=True, slots=True)
class RawJpegPair:
    """A review-only relationship between a RAW and JPEG file."""

    raw_volume_id: str
    raw_path: str
    jpeg_volume_id: str
    jpeg_path: str
    capture_datetime: str


def find_raw_jpeg_pairs(
    catalog: InventoryCatalog, volume_id: str | None = None
) -> list[RawJpegPair]:
    """Find pairs sharing directory, stem and embedded capture timestamp.

    Filename matching alone is deliberately insufficient. Both files must have
    successfully extracted, identical capture timestamps.
    """
    statement = (
        select(MediaFileRecord, MediaMetadataRecord)
        .join(
            MediaMetadataRecord,
            MediaMetadataRecord.media_file_id == MediaFileRecord.id,
        )
        .where(
            MediaMetadataRecord.status == "found",
            MediaMetadataRecord.capture_datetime.is_not(None),
        )
        .order_by(MediaFileRecord.volume_id, MediaFileRecord.relative_path)
    )
    if volume_id is not None:
        statement = statement.where(MediaFileRecord.volume_id == volume_id)

    raw_files: dict[tuple[str, str, str], list[tuple[str, str]]] = {}
    jpeg_files: dict[tuple[str, str, str], list[tuple[str, str]]] = {}
    with catalog.session() as session:
        rows = session.execute(statement).all()

    for media, metadata in rows:
        path = Path(media.relative_path)
        extension = path.suffix.casefold()
        if extension not in RAW_EXTENSIONS | JPEG_EXTENSIONS:
            continue
        key = (
            media.volume_id,
            path.parent.as_posix().casefold(),
            f"{path.stem.casefold()}|{metadata.capture_datetime}",
        )
        target = raw_files if extension in RAW_EXTENSIONS else jpeg_files
        target.setdefault(key, []).append((media.volume_id, media.relative_path))

    pairs: list[RawJpegPair] = []
    for key in sorted(raw_files.keys() & jpeg_files.keys()):
        # Ambiguous one-to-many matches are not guessed.
        if len(raw_files[key]) != 1 or len(jpeg_files[key]) != 1:
            continue
        raw_volume, raw_path = raw_files[key][0]
        jpeg_volume, jpeg_path = jpeg_files[key][0]
        capture_datetime = key[2].split("|", 1)[1]
        pairs.append(
            RawJpegPair(raw_volume, raw_path, jpeg_volume, jpeg_path, capture_datetime)
        )
    return pairs
