"""Dry-run planning and journalling for corrected-metadata exports.

This module deliberately does not write image metadata or copy files. It establishes
safe, inspectable export plans for the format-specific writer added in the next step.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import DateTime, ForeignKey, Integer, String, select
from sqlalchemy.orm import Mapped, mapped_column

from photo_archive.application.metadata.service import MediaMetadataRecord
from photo_archive.application.timestamp_correction.service import corrected_timestamps_for_volume
from photo_archive.infrastructure.database.catalog import (
    Base,
    InventoryCatalog,
    MediaFileRecord,
    MediaHashRecord,
    VolumeRecord,
)


class MetadataExportJobRecord(Base):
    """One dry-run or execution record for a corrected-metadata export."""

    __tablename__ = "metadata_export_jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    volume_id: Mapped[str] = mapped_column(ForeignKey("volumes.id"), index=True)
    source_root: Mapped[str] = mapped_column(String(2048))
    destination_root: Mapped[str] = mapped_column(String(2048))
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_summary: Mapped[str | None] = mapped_column(String(2000), nullable=True)


class MetadataExportFileRecord(Base):
    """Per-file export journal entry; source and output hashes are recorded separately."""

    __tablename__ = "metadata_export_files"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[str] = mapped_column(
        ForeignKey("metadata_export_jobs.id"), index=True, nullable=False
    )
    relative_path: Mapped[str] = mapped_column(String(4096), nullable=False)
    source_path: Mapped[str] = mapped_column(String(4096), nullable=False)
    destination_path: Mapped[str] = mapped_column(String(4096), nullable=False)
    source_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    original_timestamp: Mapped[str] = mapped_column(String(64), nullable=False)
    corrected_timestamp: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    output_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    metadata_tags_changed: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    verification_result: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    writer_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    writer_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    error: Mapped[str | None] = mapped_column(String(2000), nullable=True)


@dataclass(frozen=True, slots=True)
class MetadataExportItem:
    relative_path: str
    source_path: Path
    destination_path: Path
    source_sha256: str
    original_timestamp: str
    corrected_timestamp: str
    status: str
    detail: str = ""


@dataclass(frozen=True, slots=True)
class MetadataExportPlan:
    job_id: str
    volume_id: str
    source_root: Path
    destination_root: Path
    items: tuple[MetadataExportItem, ...]
    ready: bool
    total_bytes: int


def _is_within(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
    except ValueError:
        return False
    return True


def _has_symlink_component(path: Path, root: Path) -> bool:
    current = root
    for part in path.relative_to(root).parts:
        current = current / part
        if current.is_symlink():
            return True
    return False


def _timestamp(value: str) -> str:
    """Normalise display precision without inventing timezone information."""
    return value


def plan_corrected_metadata_export(
    catalog: InventoryCatalog,
    volume_id: str,
    destination_root: Path,
) -> MetadataExportPlan:
    """Create a persistent, read-only dry-run plan for corrected capture timestamps.

    The plan does not create destination directories, copy files, or modify source
    metadata. Existing destinations, stale hashes, unsafe paths, and missing
    timestamps block the plan rather than being silently skipped.
    """
    from uuid import uuid4

    with catalog.session() as session:
        volume = session.get(VolumeRecord, volume_id)
        if volume is None:
            raise ValueError(f"Unknown volume: {volume_id}")
        source_root = Path(volume.mount_path_last_seen).expanduser().resolve(strict=True)
        rows = session.execute(
            select(
                MediaFileRecord.id,
                MediaFileRecord.relative_path,
                MediaFileRecord.size_bytes,
                MediaFileRecord.mtime_ns,
                MediaFileRecord.file_status,
                MediaHashRecord.sha256,
                MediaHashRecord.size_bytes.label("hash_size"),
                MediaHashRecord.mtime_ns.label("hash_mtime"),
                MediaHashRecord.status.label("hash_status"),
                MediaMetadataRecord.capture_datetime,
            )
            .outerjoin(
                MediaHashRecord, MediaHashRecord.media_file_id == MediaFileRecord.id
            )
            .outerjoin(
                MediaMetadataRecord,
                MediaMetadataRecord.media_file_id == MediaFileRecord.id,
            )
            .where(MediaFileRecord.volume_id == volume_id)
            .order_by(MediaFileRecord.relative_path)
        ).all()

    if not source_root.is_dir():
        raise NotADirectoryError(f"Source volume is not mounted: {source_root}")
    target_root = destination_root.expanduser().resolve(strict=False)
    if target_root == source_root or _is_within(target_root, source_root):
        raise ValueError("Export destination must not be the source volume or inside it.")
    if _is_within(source_root, target_root):
        raise ValueError("Export destination must not contain the source volume.")

    corrected = corrected_timestamps_for_volume(catalog, volume_id)
    now = datetime.now(UTC)
    job_id = str(uuid4())
    items: list[MetadataExportItem] = []

    for row in rows:
        original_value, corrected_value = corrected.get(row.id, (None, None))
        if original_value is None or corrected_value is None or original_value == corrected_value:
            continue

        relative = Path(row.relative_path)
        source = source_root / relative
        destination = target_root / relative
        status = "ready"
        detail = ""

        if relative.is_absolute() or ".." in relative.parts:
            status, detail = "unsafe_path", "Catalogued path escapes the source root."
        elif source.suffix.lower() not in {".jpg", ".jpeg"}:
            status, detail = "unsupported_format", "Only JPEG metadata export is currently supported."
        elif row.file_status != "present":
            status, detail = "source_not_present", "Source is not marked present in the catalogue."
        elif row.hash_status != "hashed" or not row.sha256:
            status, detail = "missing_source_hash", "A successful SHA-256 baseline is required."
        else:
            try:
                stat = source.stat()
            except OSError as exc:
                status, detail = "source_unavailable", str(exc)
            else:
                if _has_symlink_component(source, source_root) or not source.is_file():
                    status, detail = "unsafe_source", "Source is a symlink or not a regular file."
                elif (stat.st_size, stat.st_mtime_ns) != (row.size_bytes, row.mtime_ns):
                    status, detail = "source_changed", "Source differs from the inventory observation."
                elif (stat.st_size, stat.st_mtime_ns) != (row.hash_size, row.hash_mtime):
                    status, detail = "stale_source_hash", "SHA-256 baseline does not match current source."
                elif _has_symlink_component(destination, target_root):
                    status, detail = "unsafe_destination", "Destination path contains a symlink."
                elif destination.exists() or destination.is_symlink():
                    status, detail = "destination_exists", "Export never overwrites an existing destination."

        items.append(
            MetadataExportItem(
                relative_path=row.relative_path,
                source_path=source,
                destination_path=destination,
                source_sha256=row.sha256 or "",
                original_timestamp=_timestamp(original_value),
                corrected_timestamp=_timestamp(corrected_value),
                status=status,
                detail=detail,
            )
        )

    ready = bool(items) and all(item.status == "ready" for item in items)
    total_bytes = sum(item.source_path.stat().st_size for item in items if item.status == "ready")

    with catalog.session() as session, session.begin():
        session.add(
            MetadataExportJobRecord(
                id=job_id,
                volume_id=volume_id,
                source_root=str(source_root),
                destination_root=str(target_root),
                status="planned" if ready else "blocked",
                created_at=now,
                updated_at=now,
                completed_at=None,
                error_summary=None if ready else "One or more export items failed preflight checks.",
            )
        )
        for item in items:
            session.add(
                MetadataExportFileRecord(
                    job_id=job_id,
                    relative_path=item.relative_path,
                    source_path=str(item.source_path),
                    destination_path=str(item.destination_path),
                    source_sha256=item.source_sha256,
                    original_timestamp=item.original_timestamp,
                    corrected_timestamp=item.corrected_timestamp,
                    status=item.status,
                    output_sha256=None,
                    metadata_tags_changed=None,
                    verification_result=None,
                    updated_at=now,
                    error=item.detail or None,
                )
            )

    return MetadataExportPlan(
        job_id=job_id,
        volume_id=volume_id,
        source_root=source_root,
        destination_root=target_root,
        items=tuple(items),
        ready=ready,
        total_bytes=total_bytes,
    )
