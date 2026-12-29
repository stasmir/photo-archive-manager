"""Recovery helpers for interrupted corrected-metadata exports."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import piexif
from sqlalchemy import select

from photo_archive.application.metadata_export.jpeg_writer import (
    _WRITER_NAME,
    _WRITER_VERSION,
    _exif_timestamp,
    _has_symlink_component,
    _sha256,
)
from photo_archive.application.metadata_export.service import (
    MetadataExportFileRecord,
    MetadataExportJobRecord,
)
from photo_archive.infrastructure.database.catalog import InventoryCatalog


@dataclass(frozen=True, slots=True)
class MetadataExportRecoveryResult:
    """Disk/journal reconciliation result for one export job."""

    job_id: str
    ready_to_resume: bool
    verified_paths: tuple[Path, ...]
    pending_paths: tuple[Path, ...]
    conflicts: tuple[str, ...]


def _has_corrected_capture_time(path: Path, corrected: str) -> bool:
    try:
        exif = piexif.load(str(path))
        return exif["Exif"].get(piexif.ExifIFD.DateTimeOriginal) == _exif_timestamp(
            corrected
        )
    except (OSError, ValueError, KeyError, piexif.InvalidImageDataError):
        return False


def recover_corrected_metadata_export(
    catalog: InventoryCatalog, job_id: str
) -> MetadataExportRecoveryResult:
    """Reconcile journal and disk state without overwriting or deleting user files.

    Verified outputs are retained. A published file left behind by a crash is
    adopted only if its corrected EXIF timestamp and any recorded output hash
    match. Missing outputs become ready for a subsequent call to the executor.
    Ambiguous or modified destinations are left untouched and block recovery.
    """
    with catalog.session() as session:
        job = session.get(MetadataExportJobRecord, job_id)
        if job is None:
            raise ValueError(f"Unknown metadata export job: {job_id}")
        if job.status == "completed":
            rows = session.scalars(
                select(MetadataExportFileRecord).where(
                    MetadataExportFileRecord.job_id == job_id
                )
            ).all()
            verified = tuple(
                Path(row.destination_path) for row in rows if row.status == "verified"
            )
            return MetadataExportRecoveryResult(job_id, False, verified, (), ())
        if job.status not in {"running", "failed", "recovery_blocked", "planned"}:
            raise ValueError(f"Export job cannot be recovered from state: {job.status}")
        entries = session.scalars(
            select(MetadataExportFileRecord)
            .where(MetadataExportFileRecord.job_id == job_id)
            .order_by(MetadataExportFileRecord.relative_path)
        ).all()
        source_root = Path(job.source_root)
        destination_root = Path(job.destination_root)

    verified: list[Path] = []
    pending: list[Path] = []
    conflicts: list[str] = []
    now = datetime.now(UTC)

    with catalog.session() as session, session.begin():
        job = session.get(MetadataExportJobRecord, job_id)
        assert job is not None
        for snapshot in entries:
            record = session.get(MetadataExportFileRecord, snapshot.id)
            assert record is not None
            source = Path(record.source_path)
            destination = Path(record.destination_path)

            if _has_symlink_component(source, source_root) or not source.is_file():
                record.status = "recovery_conflict"
                record.error = "Source is missing or unsafe during recovery."
                conflicts.append(record.relative_path)
                record.updated_at = now
                continue
            if _sha256(source) != record.source_sha256:
                record.status = "recovery_conflict"
                record.error = "Source hash changed; recovery will not continue."
                conflicts.append(record.relative_path)
                record.updated_at = now
                continue

            if destination.parent.is_dir() and not destination.parent.is_symlink():
                for partial in destination.parent.glob(f".{destination.name}.*.partial"):
                    if partial.is_file() and not partial.is_symlink():
                        partial.unlink(missing_ok=True)

            if destination.exists() or destination.is_symlink():
                if (
                    destination.is_symlink()
                    or _has_symlink_component(destination, destination_root)
                    or not destination.is_file()
                    or not _has_corrected_capture_time(
                        destination, record.corrected_timestamp
                    )
                ):
                    record.status = "recovery_conflict"
                    record.error = (
                        "Destination exists but cannot be verified; it was left untouched."
                    )
                    conflicts.append(record.relative_path)
                else:
                    output_hash = _sha256(destination)
                    if record.output_sha256 and record.output_sha256 != output_hash:
                        record.status = "recovery_conflict"
                        record.error = (
                            "Destination hash differs from the journal; it was left untouched."
                        )
                        conflicts.append(record.relative_path)
                    else:
                        record.status = "verified"
                        record.output_sha256 = output_hash
                        record.verification_result = (
                            f"{_WRITER_NAME} {_WRITER_VERSION}; recovered EXIF read-back "
                            "and output SHA-256 verified"
                        )
                        record.metadata_tags_changed = (
                            record.metadata_tags_changed or "EXIF DateTimeOriginal"
                        )
                        record.error = None
                        verified.append(destination)
            else:
                record.status = "ready"
                record.error = None
                record.output_sha256 = None
                record.metadata_tags_changed = None
                record.verification_result = None
                pending.append(destination)
            record.updated_at = now

        if conflicts:
            job.status = "recovery_blocked"
            job.error_summary = (
                "Recovery requires manual inspection: " + ", ".join(conflicts[:10])
            )[:2000]
        elif pending:
            job.status = "planned"
            job.error_summary = None
        else:
            job.status = "completed"
            job.completed_at = now
            job.error_summary = None
        job.updated_at = now

    return MetadataExportRecoveryResult(
        job_id=job_id,
        ready_to_resume=bool(pending) and not conflicts,
        verified_paths=tuple(verified),
        pending_paths=tuple(pending),
        conflicts=tuple(conflicts),
    )
