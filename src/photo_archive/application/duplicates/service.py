"""Read-only exact duplicate detection using SHA-256."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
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
class HashingSummary:
    processed: int
    unchanged: int
    changed: int
    errors: int


@dataclass(frozen=True, slots=True)
class ExactDuplicateGroup:
    sha256: str
    size_bytes: int
    files: tuple[tuple[str, str], ...]


def hash_volume(
    catalog: InventoryCatalog,
    volume_id: str,
    *,
    force: bool = False,
) -> HashingSummary:
    """Hash catalogued media on a mounted volume, never writing to source files."""
    with catalog.session() as session:
        volume = session.get(VolumeRecord, volume_id)
        if volume is None:
            raise ValueError(f"Unknown volume: {volume_id}")
        root = Path(volume.mount_path_last_seen)
        rows = session.scalars(
            select(MediaFileRecord)
            .where(MediaFileRecord.volume_id == volume_id)
            .order_by(MediaFileRecord.relative_path)
        ).all()
        candidates = [
            (row.id, row.relative_path, row.size_bytes, row.mtime_ns)
            for row in rows
        ]

    if not root.is_dir():
        raise FileNotFoundError(f"Volume is not currently mounted: {root}")

    processed = unchanged = changed = errors = 0
    for media_file_id, relative_path, catalog_size, catalog_mtime in candidates:
        path = root / relative_path
        try:
            before = path.stat()
        except OSError as exc:
            _save_hash(catalog, media_file_id, None, catalog_size, catalog_mtime,
                       "error", f"{type(exc).__name__}: {exc}")
            errors += 1
            continue

        if before.st_size != catalog_size or before.st_mtime_ns != catalog_mtime:
            _save_hash(catalog, media_file_id, None, before.st_size, before.st_mtime_ns,
                       "changed_since_scan", "File differs from the last inventory scan.")
            changed += 1
            continue

        if not force:
            with catalog.session() as session:
                previous = session.get(MediaHashRecord, media_file_id)
                if (
                    previous is not None
                    and previous.status == "hashed"
                    and previous.size_bytes == before.st_size
                    and previous.mtime_ns == before.st_mtime_ns
                    and previous.sha256
                ):
                    unchanged += 1
                    continue

        try:
            digest = sha256_file(path)
            after = path.stat()
        except OSError as exc:
            _save_hash(catalog, media_file_id, None, before.st_size, before.st_mtime_ns,
                       "error", f"{type(exc).__name__}: {exc}")
            errors += 1
            continue

        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            _save_hash(catalog, media_file_id, None, after.st_size, after.st_mtime_ns,
                       "changed_during_hash", "File changed while it was being hashed.")
            changed += 1
            continue

        _save_hash(catalog, media_file_id, digest, after.st_size, after.st_mtime_ns,
                   "hashed", None)
        processed += 1

    return HashingSummary(processed, unchanged, changed, errors)


def _save_hash(
    catalog: InventoryCatalog,
    media_file_id: int,
    digest: str | None,
    size_bytes: int,
    mtime_ns: int,
    status: str,
    error: str | None,
) -> None:
    with catalog.session() as session, session.begin():
        record = session.get(MediaHashRecord, media_file_id)
        if record is None:
            record = MediaHashRecord(media_file_id=media_file_id)
            session.add(record)
        record.sha256 = digest
        record.size_bytes = size_bytes
        record.mtime_ns = mtime_ns
        record.status = status
        record.error = error
        record.hashed_at = datetime.now(UTC)


def find_exact_duplicates(
    catalog: InventoryCatalog,
    volume_id: str | None = None,
) -> list[ExactDuplicateGroup]:
    """Return groups of catalogued files with identical SHA-256 digests."""
    statement = (
        select(MediaHashRecord, MediaFileRecord)
        .join(MediaFileRecord, MediaFileRecord.id == MediaHashRecord.media_file_id)
        .where(MediaHashRecord.status == "hashed", MediaHashRecord.sha256.is_not(None))
        .order_by(MediaHashRecord.sha256, MediaFileRecord.relative_path)
    )
    if volume_id is not None:
        statement = statement.where(MediaFileRecord.volume_id == volume_id)

    grouped: dict[str, list[tuple[str, str, int]]] = {}
    with catalog.session() as session:
        for hash_record, media_record in session.execute(statement):
            assert hash_record.sha256 is not None
            grouped.setdefault(hash_record.sha256, []).append(
                (media_record.volume_id, media_record.relative_path, hash_record.size_bytes)
            )

    return [
        ExactDuplicateGroup(
            sha256=digest,
            size_bytes=items[0][2],
            files=tuple((volume, path) for volume, path, _size in items),
        )
        for digest, items in grouped.items()
        if len(items) > 1
    ]
