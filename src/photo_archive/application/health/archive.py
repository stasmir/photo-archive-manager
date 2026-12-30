"""Read-only archive health summaries derived from the local catalogue."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import shutil
from pathlib import Path

from sqlalchemy import select

from photo_archive.infrastructure.database.catalog import (
    InventoryCatalog,
    MediaFileRecord,
    MediaHashRecord,
    ScanJobRecord,
    VolumeRecord,
)


@dataclass(frozen=True, slots=True)
class VolumeHealth:
    """Inventory and integrity coverage for one registered volume."""

    volume_id: str
    name: str
    mount_path: str
    mounted: bool
    file_count: int
    present_count: int
    missing_count: int
    total_bytes: int
    filesystem_total_bytes: int | None
    filesystem_free_bytes: int | None
    filesystem_used_percent: float | None
    hashed_count: int
    hash_missing_count: int
    hash_error_count: int
    failed_scan_count: int
    latest_scan_status: str | None
    latest_scan_at: datetime | None


@dataclass(frozen=True, slots=True)
class ArchiveHealthReport:
    """Read-only health overview for all registered volumes."""

    volumes: tuple[VolumeHealth, ...]
    total_files: int
    total_bytes: int
    offline_volumes: int
    missing_files: int
    files_without_hash: int
    hash_errors: int
    failed_scans: int


def build_archive_health_report(catalog: InventoryCatalog) -> ArchiveHealthReport:
    """Summarise catalogue state without touching mounted media or changing records.

    Mount availability is observed from the last-known mount path at report time.
    Offline volumes remain represented with their catalogue counts; they are never
    treated as empty and no scan or verification is started automatically.
    """
    with catalog.session() as session:
        volumes = session.scalars(
            select(VolumeRecord).order_by(VolumeRecord.volume_name, VolumeRecord.id)
        ).all()
        file_rows = session.execute(
            select(MediaFileRecord, MediaHashRecord)
            .outerjoin(
                MediaHashRecord,
                MediaHashRecord.media_file_id == MediaFileRecord.id,
            )
            .order_by(MediaFileRecord.volume_id, MediaFileRecord.relative_path)
        ).all()
        scan_rows = session.scalars(
            select(ScanJobRecord).order_by(ScanJobRecord.updated_at.desc())
        ).all()

        scans_by_volume: dict[str, list[ScanJobRecord]] = {}
        for scan in scan_rows:
            scans_by_volume.setdefault(scan.volume_id, []).append(scan)

        files_by_volume: dict[str, list[tuple[MediaFileRecord, MediaHashRecord | None]]] = {}
        for media, hash_record in file_rows:
            files_by_volume.setdefault(media.volume_id, []).append((media, hash_record))

        result: list[VolumeHealth] = []
        for volume in volumes:
            files = files_by_volume.get(volume.id, [])
            scans = scans_by_volume.get(volume.id, [])
            latest = scans[0] if scans else None
            mount_path = Path(volume.mount_path_last_seen)
            mounted = mount_path.is_dir()
            try:
                usage = shutil.disk_usage(mount_path) if mounted else None
            except OSError:
                mounted = False
                usage = None
            present_count = sum(media.file_status == "present" for media, _ in files)
            missing_count = sum(media.file_status == "missing" for media, _ in files)
            hashed_count = sum(
                hash_record is not None
                and hash_record.status == "hashed"
                and bool(hash_record.sha256)
                for _, hash_record in files
            )
            hash_missing_count = sum(
                hash_record is None
                or hash_record.status != "hashed"
                or not hash_record.sha256
                for _, hash_record in files
            )
            hash_error_count = sum(
                hash_record is not None and hash_record.status == "error"
                for _, hash_record in files
            )
            result.append(
                VolumeHealth(
                    volume_id=volume.id,
                    name=volume.volume_name or volume.id,
                    mount_path=volume.mount_path_last_seen,
                    mounted=mounted,
                    file_count=len(files),
                    present_count=present_count,
                    missing_count=missing_count,
                    total_bytes=sum(media.size_bytes for media, _ in files),
                    filesystem_total_bytes=usage.total if usage else None,
                    filesystem_free_bytes=usage.free if usage else None,
                    filesystem_used_percent=(
                        round((usage.used / usage.total) * 100, 1)
                        if usage and usage.total
                        else None
                    ),
                    hashed_count=hashed_count,
                    hash_missing_count=hash_missing_count,
                    hash_error_count=hash_error_count,
                    failed_scan_count=sum(scan.status == "failed" for scan in scans),
                    latest_scan_status=latest.status if latest else None,
                    latest_scan_at=latest.updated_at if latest else None,
                )
            )

    return ArchiveHealthReport(
        volumes=tuple(result),
        total_files=sum(volume.file_count for volume in result),
        total_bytes=sum(volume.total_bytes for volume in result),
        offline_volumes=sum(not volume.mounted for volume in result),
        missing_files=sum(volume.missing_count for volume in result),
        files_without_hash=sum(volume.hash_missing_count for volume in result),
        hash_errors=sum(volume.hash_error_count for volume in result),
        failed_scans=sum(volume.failed_scan_count for volume in result),
    )
