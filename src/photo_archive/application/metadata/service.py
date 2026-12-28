"""Application service for read-only capture and camera metadata extraction."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import DateTime, ForeignKey, String, select
from sqlalchemy.orm import Mapped, mapped_column

from photo_archive.infrastructure.database.catalog import (
    Base,
    InventoryCatalog,
    MediaFileRecord,
    VolumeRecord,
)
from photo_archive.infrastructure.metadata.exif_reader import extract_capture_metadata


class MediaMetadataRecord(Base):
    """Additive capture metadata table; existing inventory rows remain untouched."""

    __tablename__ = "media_metadata"

    media_file_id: Mapped[int] = mapped_column(
        ForeignKey("media_files.id"), primary_key=True
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    capture_datetime: Mapped[str | None] = mapped_column(String(32), nullable=True)
    source_tag: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    extracted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class MediaCameraMetadataRecord(Base):
    """Private camera metadata stored separately from ordinary catalogue exports."""

    __tablename__ = "media_camera_metadata"

    media_file_id: Mapped[int] = mapped_column(
        ForeignKey("media_files.id"), primary_key=True
    )
    camera_make: Mapped[str | None] = mapped_column(String(128), nullable=True)
    camera_model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    camera_serial_number: Mapped[str | None] = mapped_column(String(256), nullable=True)
    extracted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


def extract_volume_metadata(catalog: InventoryCatalog, volume_id: str) -> int:
    """Extract metadata for every catalogued image on a currently mounted volume."""
    with catalog.session() as session:
        volume = session.get(VolumeRecord, volume_id)
        if volume is None:
            raise ValueError(f"Unknown volume: {volume_id}")
        root = Path(volume.mount_path_last_seen)
        rows = session.scalars(
            select(MediaFileRecord)
            .where(
                MediaFileRecord.volume_id == volume_id,
                MediaFileRecord.media_kind == "image",
            )
            .order_by(MediaFileRecord.relative_path)
        ).all()
        paths = [(row.id, row.relative_path) for row in rows]

    if not root.is_dir():
        raise FileNotFoundError(f"Volume is not currently mounted: {root}")

    processed = 0
    for media_file_id, relative_path in paths:
        result = extract_capture_metadata(root / relative_path)
        extracted_at = datetime.now(UTC)
        with catalog.session() as session, session.begin():
            record = session.get(MediaMetadataRecord, media_file_id)
            if record is None:
                record = MediaMetadataRecord(media_file_id=media_file_id)
                session.add(record)
            record.status = result.status
            record.capture_datetime = result.capture_datetime
            record.source_tag = result.source_tag
            record.error = result.error
            record.extracted_at = extracted_at

            camera_record = session.get(MediaCameraMetadataRecord, media_file_id)
            if camera_record is None:
                camera_record = MediaCameraMetadataRecord(media_file_id=media_file_id)
                session.add(camera_record)
            camera_record.camera_make = result.camera_make
            camera_record.camera_model = result.camera_model
            camera_record.camera_serial_number = result.camera_serial_number
            camera_record.extracted_at = extracted_at
        processed += 1
    return processed
