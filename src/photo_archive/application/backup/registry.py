"""Explicit backup-set registration and read-only SHA-256 verification."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select

from photo_archive.infrastructure.database.catalog import (
    BackupFileVerificationRecord,
    BackupSetRecord,
    InventoryCatalog,
    MediaFileRecord,
    MediaHashRecord,
    VolumeRecord,
)
from photo_archive.infrastructure.hashing.sha256 import sha256_file


@dataclass(frozen=True, slots=True)
class BackupVerificationSummary:
    backup_set_id: str
    checked: int
    verified: int
    missing: int
    mismatched: int
    missing_baseline: int
    errors: int


def _contains_symlink(path: Path, root: Path) -> bool:
    current = root
    for part in path.relative_to(root).parts:
        current = current / part
        if current.is_symlink():
            return True
    return False


def register_backup_set(
    catalog: InventoryCatalog,
    source_volume_id: str,
    backup_root: Path,
    *,
    name: str = "",
) -> BackupSetRecord:
    """Register a directory mirror for a source volume; never copy or alter files."""
    supplied_root = backup_root.expanduser()
    if supplied_root.is_symlink():
        raise ValueError("Backup root must not be a symbolic link.")

    with catalog.session() as session:
        volume = session.get(VolumeRecord, source_volume_id)
        if volume is None:
            raise ValueError(f"Unknown source volume: {source_volume_id}")
        source_root = Path(volume.mount_path_last_seen).expanduser().resolve(strict=False)
        candidate_root = supplied_root.resolve(strict=False)
        if (
            candidate_root == source_root
            or candidate_root.is_relative_to(source_root)
            or source_root.is_relative_to(candidate_root)
        ):
            raise ValueError("Backup root must not overlap the source volume root.")

    root = supplied_root.resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Backup root must be an existing directory.")

    with catalog.session() as session:
        existing = session.scalar(
            select(BackupSetRecord).where(
                BackupSetRecord.source_volume_id == source_volume_id,
                BackupSetRecord.backup_root == str(root),
            )
        )
        if existing is not None:
            return existing

    now = datetime.now(UTC)
    record = BackupSetRecord(
        id=str(uuid4()),
        source_volume_id=source_volume_id,
        name=name.strip() or root.name,
        backup_root=str(root),
        status="registered",
        created_at=now,
        updated_at=now,
    )
    with catalog.session() as session, session.begin():
        session.add(record)
        session.flush()
        session.expunge(record)
    return record


def verify_backup_set(
    catalog: InventoryCatalog, backup_set_id: str
) -> BackupVerificationSummary:
    """Verify mirrored files against catalogued source SHA-256 baselines.

    The source volume does not need to be mounted. This reads only the registered
    backup directory and catalogue; it never updates source media or its hashes.
    """
    with catalog.session() as session:
        backup_set = session.get(BackupSetRecord, backup_set_id)
        if backup_set is None:
            raise ValueError(f"Unknown backup set: {backup_set_id}")
        root = Path(backup_set.backup_root)
        if root.is_symlink() or not root.is_dir():
            raise FileNotFoundError(f"Backup root is unavailable or unsafe: {root}")
        rows = session.execute(
            select(MediaFileRecord, MediaHashRecord)
            .outerjoin(
                MediaHashRecord,
                MediaHashRecord.media_file_id == MediaFileRecord.id,
            )
            .where(
                MediaFileRecord.volume_id == backup_set.source_volume_id,
                MediaFileRecord.file_status == "present",
            )
            .order_by(MediaFileRecord.relative_path)
        ).all()

    checked = verified = missing = mismatched = missing_baseline = errors = 0
    now = datetime.now(UTC)
    results: list[tuple[int, str, str | None, str | None, str, str | None]] = []
    for media, hash_record in rows:
        expected = (
            hash_record.sha256
            if hash_record is not None
            and hash_record.status == "hashed"
            and hash_record.sha256
            else None
        )
        relative = Path(media.relative_path)
        destination = root / relative
        observed: str | None = None
        detail: str | None = None

        if relative.is_absolute() or ".." in relative.parts:
            status = "unsafe_path"
            detail = "Catalogued relative path escapes the backup root."
            errors += 1
        elif expected is None:
            status = "missing_baseline"
            detail = "No successful source SHA-256 baseline is recorded."
            missing_baseline += 1
        elif _contains_symlink(destination, root):
            status = "unsafe_path"
            detail = "Backup path contains a symbolic link."
            errors += 1
        elif not destination.is_file():
            status = "missing"
            detail = "Backup copy is missing."
            missing += 1
        else:
            try:
                observed = sha256_file(destination)
            except OSError as exc:
                status = "error"
                detail = f"{type(exc).__name__}: {exc}"
                errors += 1
            else:
                checked += 1
                if observed == expected:
                    status = "verified"
                    verified += 1
                else:
                    status = "mismatch"
                    detail = "Backup SHA-256 differs from the catalogued source baseline."
                    mismatched += 1

        results.append((media.id, media.relative_path, expected, observed, status, detail))

    with catalog.session() as session, session.begin():
        current_set = session.get(BackupSetRecord, backup_set_id)
        if current_set is None:
            raise ValueError(f"Backup set disappeared during verification: {backup_set_id}")
        for media_id, relative_path, expected, observed, status, detail in results:
            record = session.scalar(
                select(BackupFileVerificationRecord).where(
                    BackupFileVerificationRecord.backup_set_id == backup_set_id,
                    BackupFileVerificationRecord.media_file_id == media_id,
                )
            )
            if record is None:
                record = BackupFileVerificationRecord(
                    backup_set_id=backup_set_id,
                    media_file_id=media_id,
                    relative_path=relative_path,
                    expected_sha256=expected,
                    observed_sha256=observed,
                    status=status,
                    detail=detail,
                    checked_at=now,
                )
                session.add(record)
            else:
                record.relative_path = relative_path
                record.expected_sha256 = expected
                record.observed_sha256 = observed
                record.status = status
                record.detail = detail
                record.checked_at = now
        current_set.status = (
            "verified"
            if results and verified == len(results)
            else "issues"
            if results
            else "empty"
        )
        current_set.updated_at = now
        current_set.last_verified_at = now

    return BackupVerificationSummary(
        backup_set_id=backup_set_id,
        checked=checked,
        verified=verified,
        missing=missing,
        mismatched=mismatched,
        missing_baseline=missing_baseline,
        errors=errors,
    )
