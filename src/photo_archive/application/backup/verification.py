"""Independent read-only verification of catalogued media hashes."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select

from photo_archive.infrastructure.database.catalog import (
    InventoryCatalog,
    MediaFileRecord,
    MediaHashRecord,
    VolumeRecord,
)
from photo_archive.infrastructure.hashing.sha256 import sha256_file


@dataclass(frozen=True, slots=True)
class VerificationIssue:
    relative_path: str
    status: str
    detail: str


@dataclass(frozen=True, slots=True)
class VerificationReport:
    volume_id: str
    checked: int
    verified: int
    issues: tuple[VerificationIssue, ...]


def verify_volume(catalog: InventoryCatalog, volume_id: str) -> VerificationReport:
    """Re-hash catalogued files and compare them with previously stored SHA-256.

    Verification never updates the catalog or source media. Files without a
    successful prior hash are reported as missing_baseline, not silently trusted.
    """
    with catalog.session() as session:
        volume = session.get(VolumeRecord, volume_id)
        if volume is None:
            raise ValueError(f"Unknown volume: {volume_id}")
        root = Path(volume.mount_path_last_seen)
        rows = session.execute(
            select(MediaFileRecord, MediaHashRecord)
            .outerjoin(
                MediaHashRecord,
                MediaHashRecord.media_file_id == MediaFileRecord.id,
            )
            .where(MediaFileRecord.volume_id == volume_id)
            .order_by(MediaFileRecord.relative_path)
        ).all()
        candidates = [
            (
                media.relative_path,
                media.size_bytes,
                media.mtime_ns,
                hash_record.sha256 if hash_record else None,
                hash_record.size_bytes if hash_record else None,
                hash_record.mtime_ns if hash_record else None,
                hash_record.status if hash_record else None,
            )
            for media, hash_record in rows
        ]

    if not root.is_dir():
        raise FileNotFoundError(f"Volume is not currently mounted: {root}")

    issues: list[VerificationIssue] = []
    checked = verified = 0
    for relative_path, catalog_size, catalog_mtime, expected, hash_size, hash_mtime, status in candidates:
        if status != "hashed" or not expected:
            issues.append(VerificationIssue(relative_path, "missing_baseline", "No successful SHA-256 baseline is recorded."))
            continue

        path = root / relative_path
        try:
            before = path.stat()
            if (before.st_size, before.st_mtime_ns) != (catalog_size, catalog_mtime):
                issues.append(VerificationIssue(relative_path, "changed_since_scan", "File metadata differs from the inventory scan."))
                continue
            if (before.st_size, before.st_mtime_ns) != (hash_size, hash_mtime):
                issues.append(VerificationIssue(relative_path, "changed_since_hash", "File metadata differs from the stored hash observation."))
                continue

            actual = sha256_file(path)
            after = path.stat()
        except OSError as exc:
            issues.append(VerificationIssue(relative_path, "unreadable_or_missing", f"{type(exc).__name__}: {exc}"))
            continue

        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            issues.append(VerificationIssue(relative_path, "changed_during_verification", "File changed while it was being verified."))
        elif actual != expected:
            issues.append(VerificationIssue(relative_path, "hash_mismatch", "SHA-256 differs from the stored baseline."))
            checked += 1
        else:
            checked += 1
            verified += 1

    return VerificationReport(volume_id, checked, verified, tuple(issues))
