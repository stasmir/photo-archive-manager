"""Dry-run planning and verified, no-overwrite media copying."""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select

from photo_archive.infrastructure.database.catalog import (
    InventoryCatalog,
    MediaFileRecord,
    MediaHashRecord,
    MigrationFileRecord,
    MigrationJobRecord,
    VolumeRecord,
)

_CHUNK_SIZE = 8 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class MigrationItem:
    relative_path: str
    size_bytes: int
    expected_sha256: str
    status: str
    detail: str = ""


@dataclass(frozen=True, slots=True)
class MigrationPlan:
    volume_id: str
    source_root: Path
    destination_root: Path
    items: tuple[MigrationItem, ...]
    total_bytes: int
    available_bytes: int
    ready: bool
    job_id: str


@dataclass(frozen=True, slots=True)
class CopiedFile:
    relative_path: str
    size_bytes: int
    sha256: str
    destination: Path


@dataclass(frozen=True, slots=True)
class MigrationResult:
    copied: tuple[CopiedFile, ...]
    failed_path: str | None
    error: str | None


def _is_within(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
    except ValueError:
        return False
    return True


def _contains_symlink(path: Path, root: Path) -> bool:
    """Return whether any existing component below root is a symlink."""
    relative = path.relative_to(root)
    current = root
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            return True
    return False


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while chunk := file.read(_CHUNK_SIZE):
            digest.update(chunk)
    return digest.hexdigest()


def _available_bytes(path: Path) -> int:
    candidate = path
    while not candidate.exists() and candidate != candidate.parent:
        candidate = candidate.parent
    if not candidate.is_dir():
        raise NotADirectoryError(f"Destination parent is not a directory: {candidate}")
    return shutil.disk_usage(candidate).free


def plan_migration(
    catalog: InventoryCatalog,
    volume_id: str,
    destination_root: Path,
) -> MigrationPlan:
    """Build a read-only migration plan; no destination directories or files are created."""
    with catalog.session() as session:
        volume = session.get(VolumeRecord, volume_id)
        if volume is None:
            raise ValueError(f"Unknown volume: {volume_id}")
        source_root = Path(volume.mount_path_last_seen).expanduser().resolve(strict=True)
        rows = session.execute(
            select(MediaFileRecord, MediaHashRecord)
            .outerjoin(
                MediaHashRecord,
                MediaHashRecord.media_file_id == MediaFileRecord.id,
            )
            .where(MediaFileRecord.volume_id == volume_id)
            .order_by(MediaFileRecord.relative_path)
        ).all()
        observations = [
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

    if not source_root.is_dir():
        raise NotADirectoryError(f"Source volume is not mounted: {source_root}")
    target_root = destination_root.expanduser().resolve(strict=False)
    if target_root == source_root or _is_within(target_root, source_root):
        raise ValueError("Destination must not be the source volume or a folder inside it.")
    if _is_within(source_root, target_root):
        raise ValueError("Destination must not contain the source volume.")

    available = _available_bytes(target_root)
    items: list[MigrationItem] = []
    for relative_path, size, mtime_ns, digest, hash_size, hash_mtime, hash_status in observations:
        relative = Path(relative_path)
        if relative.is_absolute() or ".." in relative.parts:
            items.append(MigrationItem(relative_path, size, digest or "", "unsafe_path", "Catalog path escapes the source root."))
            continue
        source = source_root / relative
        target = target_root / relative
        if hash_status != "hashed" or not digest:
            items.append(MigrationItem(relative_path, size, "", "missing_baseline", "A successful SHA-256 baseline is required."))
            continue
        try:
            stat = source.stat()
        except OSError as exc:
            items.append(MigrationItem(relative_path, size, digest, "source_unavailable", str(exc)))
            continue
        if _contains_symlink(source, source_root) or not source.is_file():
            items.append(MigrationItem(relative_path, size, digest, "unsafe_source", "Source path contains a symlink or is not a regular file."))
            continue
        if _contains_symlink(target, target_root):
            items.append(MigrationItem(relative_path, size, digest, "unsafe_destination", "Destination path contains a symlink."))
            continue
        if (stat.st_size, stat.st_mtime_ns) != (size, mtime_ns) or (stat.st_size, stat.st_mtime_ns) != (hash_size, hash_mtime):
            items.append(MigrationItem(relative_path, size, digest, "source_changed", "Source differs from the inventory or hash observation."))
            continue
        if target.exists() or target.is_symlink():
            if target.is_file() and not target.is_symlink():
                try:
                    if target.stat().st_size == size and _hash_file(target) == digest:
                        items.append(MigrationItem(relative_path, size, digest, "already_verified", "Destination matches the stored SHA-256 baseline."))
                        continue
                except OSError:
                    pass
            items.append(MigrationItem(relative_path, size, digest, "destination_exists", "Existing destination differs from the expected file and will never be overwritten."))
            continue
        items.append(MigrationItem(relative_path, size, digest, "ready"))

    total = sum(item.size_bytes for item in items if item.status == "ready")
    ready = bool(items) and all(item.status in {"ready", "already_verified"} for item in items) and total <= available
    if total > available:
        items.append(MigrationItem("", 0, "", "insufficient_space", f"Need {total:,} bytes; available {available:,} bytes."))
    now = datetime.now(UTC)
    job_id = str(uuid4())
    with catalog.session() as session, session.begin():
        session.add(MigrationJobRecord(
            id=job_id, volume_id=volume_id, source_root=str(source_root),
            destination_root=str(target_root), status="planned", started_at=now,
            updated_at=now, completed_at=None, error_summary=None,
        ))
        for item in items:
            if item.relative_path:
                session.add(MigrationFileRecord(
                    job_id=job_id, relative_path=item.relative_path, size_bytes=item.size_bytes,
                    expected_sha256=item.expected_sha256, status=item.status,
                    destination_path=str(target_root / item.relative_path), updated_at=now,
                    error=item.detail or None,
                ))
    return MigrationPlan(volume_id, source_root, target_root, tuple(items), total, available, ready, job_id)


def _copy_and_hash(source: Path, temporary: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    copied = 0
    with source.open("rb") as input_file, temporary.open("wb") as output_file:
        while chunk := input_file.read(_CHUNK_SIZE):
            output_file.write(chunk)
            digest.update(chunk)
            copied += len(chunk)
        output_file.flush()
        os.fsync(output_file.fileno())
    return digest.hexdigest(), copied


def _atomic_publish_no_replace(temporary: Path, destination: Path) -> None:
    """Atomically publish a complete file, failing if the destination exists.

    Use native no-replace rename primitives so exFAT and other filesystems do
    not need hard-link support and a crash cannot expose a partially copied file.
    """
    import ctypes
    import errno
    import sys

    source = os.fsencode(temporary)
    target = os.fsencode(destination)
    if sys.platform == "darwin":
        rename = ctypes.CDLL(None, use_errno=True).renamex_np
        rename.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint)
        rename.restype = ctypes.c_int
        result = rename(source, target, 0x00000004)  # RENAME_EXCL
    elif sys.platform.startswith("linux"):
        rename = ctypes.CDLL(None, use_errno=True).renameat2
        rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
        rename.restype = ctypes.c_int
        result = rename(-100, source, -100, target, 1)  # AT_FDCWD, RENAME_NOREPLACE
    elif sys.platform == "win32":
        # On Windows, os.rename fails rather than replacing an existing target.
        os.rename(temporary, destination)
        return
    else:
        raise OSError(errno.ENOTSUP, "Atomic no-replace publication is unsupported on this platform")

    if result != 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), str(destination))


def _publish_without_overwrite(temporary: Path, destination: Path) -> None:
    """Atomically publish a verified file without replacing an existing path."""
    _atomic_publish_no_replace(temporary, destination)
def execute_migration(plan: MigrationPlan, *, approved: bool = False, catalog: InventoryCatalog | None = None) -> MigrationResult:
    """Copy a valid plan only after explicit approval; never overwrite or delete source files."""
    if not approved:
        raise PermissionError("Migration requires explicit approval (approved=True).")
    if not plan.ready:
        raise ValueError("Migration plan is not ready; resolve every plan issue and run it again.")
    if not plan.source_root.is_dir():
        raise FileNotFoundError(f"Source volume is not mounted: {plan.source_root}")
    if plan.destination_root == plan.source_root or _is_within(plan.destination_root, plan.source_root):
        raise ValueError("Destination must not be the source volume or a folder inside it.")

    available_now = _available_bytes(plan.destination_root)
    if plan.total_bytes > available_now:
        raise OSError(
            f"Insufficient destination space at execution time: need {plan.total_bytes:,} bytes; "
            f"available {available_now:,} bytes."
        )

    copied_files: list[CopiedFile] = []
    if catalog is not None:
        with catalog.session() as session, session.begin():
            job = session.get(MigrationJobRecord, plan.job_id)
            if job is None:
                raise ValueError(f"Unknown migration journal: {plan.job_id}")
            job.status = "running"
            job.updated_at = datetime.now(UTC)
    for item in plan.items:
        if item.status == "already_verified":
            continue
        source = plan.source_root / item.relative_path
        destination = plan.destination_root / item.relative_path
        temporary: Path | None = None
        try:
            if catalog is not None:
                with catalog.session() as session, session.begin():
                    journal = session.scalar(select(MigrationFileRecord).where(MigrationFileRecord.job_id == plan.job_id, MigrationFileRecord.relative_path == item.relative_path))
                    if journal is not None:
                        journal.status = "copying"
                        journal.updated_at = datetime.now(UTC)
            before = source.stat()
            if _contains_symlink(source, plan.source_root) or not source.is_file() or before.st_size != item.size_bytes:
                raise OSError("Source path is no longer a regular, non-symlink file or its size changed.")
            if _contains_symlink(destination, plan.destination_root):
                raise OSError("Destination path contains a symlink.")
            destination.parent.mkdir(parents=True, exist_ok=True)
            if destination.exists() or destination.is_symlink():
                raise FileExistsError(f"Refusing to overwrite existing destination: {destination}")
            fd, temporary_name = tempfile.mkstemp(
                prefix=f".{destination.name}.", suffix=".partial", dir=destination.parent
            )
            os.close(fd)
            temporary = Path(temporary_name)
            digest, copied_size = _copy_and_hash(source, temporary)
            after = source.stat()
            if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                raise OSError("Source changed while it was being copied.")
            if copied_size != item.size_bytes or digest != item.expected_sha256:
                raise OSError("Copied file failed size or SHA-256 verification.")
            _publish_without_overwrite(temporary, destination)
            temporary.unlink(missing_ok=True)
            temporary = None

            # Verify the bytes read back from the actual destination, not only
            # the temporary file that was copied from the source.
            published_size = destination.stat().st_size
            published_digest = _hash_file(destination)
            if published_size != item.size_bytes or published_digest != item.expected_sha256:
                destination.unlink(missing_ok=True)
                raise OSError("Published destination failed size or SHA-256 verification.")

            copied_files.append(CopiedFile(item.relative_path, published_size, published_digest, destination))
            if catalog is not None:
                with catalog.session() as session, session.begin():
                    journal = session.scalar(select(MigrationFileRecord).where(MigrationFileRecord.job_id == plan.job_id, MigrationFileRecord.relative_path == item.relative_path))
                    if journal is not None:
                        journal.status = "verified"
                        journal.updated_at = datetime.now(UTC)
                        journal.error = None
        except OSError as exc:
            if catalog is not None:
                with catalog.session() as session, session.begin():
                    journal = session.scalar(select(MigrationFileRecord).where(MigrationFileRecord.job_id == plan.job_id, MigrationFileRecord.relative_path == item.relative_path))
                    job = session.get(MigrationJobRecord, plan.job_id)
                    if journal is not None:
                        journal.status = "failed"
                        journal.updated_at = datetime.now(UTC)
                        journal.error = f"{type(exc).__name__}: {exc}"
                    if job is not None:
                        job.status = "failed"
                        job.updated_at = datetime.now(UTC)
                        job.error_summary = f"{item.relative_path}: {type(exc).__name__}: {exc}"
            return MigrationResult(tuple(copied_files), item.relative_path, f"{type(exc).__name__}: {exc}")
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    if catalog is not None:
        with catalog.session() as session, session.begin():
            job = session.get(MigrationJobRecord, plan.job_id)
            if job is not None:
                job.status = "completed"
                job.updated_at = datetime.now(UTC)
                job.completed_at = job.updated_at
                job.error_summary = None
            rows = session.scalars(select(MigrationFileRecord).where(MigrationFileRecord.job_id == plan.job_id, MigrationFileRecord.status == "already_verified")).all()
            for journal in rows:
                journal.status = "verified"
                journal.updated_at = datetime.now(UTC)
    return MigrationResult(tuple(copied_files), None, None)
