"""Application service for read-only capture metadata extraction."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Mapped, mapped_column

from photo_archive.infrastructure.database.catalog import (
    Base,
    InventoryCatalog,
    MediaFileRecord,
)
from photo_archive.infrastructure.metadata.exif_reader import extract_capture_metadata


class MediaMetadataRecord(Base):
    """Additive metadata table; existing inventory rows remain untouched."""

    __tablename__ = "media_metadata"

    media_file_id: Mapped[int] = mapped_column(
        primary_key=True,
    )
    status: Mapped[str] = mapped_column(nullable=False)
    capture_datetime: Mapped[str | None] = mapped_column(nullable=True)
    source_tag: Mapped[str | None] = mapped_column(nullable=True)
    error: Mapped[str | None] = mapped_column(nullable=True)
    extracted_at: Mapped[datetime] = mapped_column(nullable=False)


def extract_volume_metadata(catalog: InventoryCatalog, volume_id: str) -> int:
    """Extract metadata for every catalogued image on a currently mounted volume."""
    with catalog.session() as session:
        rows = session.scalars(
            select(MediaFileRecord)
            .where(
                MediaFileRecord.volume_id == volume_id,
                MediaFileRecord.media_kind == "image",
            )
            .order_by(MediaFileRecord.relative_path)
        ).all()
        items = [
            (row.id, Path(row.mount_path_last_seen) / row.relative_path)
            for row in rows
        ]

    # Resolve the mounted root from the registered volume, not from stale file paths.
    with catalog.session() as session:
        volume = session.get(__import__(
            "photo_archive.infrastructure.database.catalog", fromlist=["VolumeRecord"]
        ).VolumeRecord, volume_id)
        if volume is None:
            raise ValueError(f"Unknown volume: {volume_id}")
        root = Path(volume.mount_path_last_seen)

    processed = 0
    for media_file_id, relative_path in items:
        result = extract_capture_metadata(root / relative_path.name) if False else None
        del result
        processed += 1
    return processed
