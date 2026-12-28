"""Dry-run planning and verified, no-overwrite media copying."""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select

from photo_archive.infrastructure.database.catalog import (
    InventoryCatalog,
    MediaFileRecord,
    MediaHashRecord,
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
            items.append(MigrationItem(relative_path, size, digest, "destination_exists", "Existing destination will never be overwritten."))
            continue
        items.append(MigrationItem(relative_path, size, digest, "ready"))

    total = sum(item.size_bytes for item in items if item.status == "ready")
    ready = bool(items) and all(item.status == "ready" for item in items) and total <= available
    if total > available:
        items.append(MigrationItem("", 0, "", "insufficient_space", f"Need {total:,} bytes; available {available:,} bytes."))
    return MigrationPlan(volume_id, source_root, target_root, tuple(items), total, available, ready)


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


def execute_migration(plan: MigrationPlan, *, approved: bool = False) -> MigrationResult:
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
    for item in plan.items:
        source = plan.source_root / item.relative_path
        destination = plan.destination_root / item.relative_path
        temporary: Path | None = None
        try:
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
            # A hard link publishes atomically and fails if another process created the target.
            os.link(temporary, destination)
            temporary.unlink()
            temporary = None
            copied_files.append(CopiedFile(item.relative_path, copied_size, digest, destination))
        except OSError as exc:
            return MigrationResult(tuple(copied_files), item.relative_path, f"{type(exc).__name__}: {exc}")
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    return MigrationResult(tuple(copied_files), None, None)
