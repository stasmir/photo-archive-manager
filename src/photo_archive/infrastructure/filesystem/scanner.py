"""Safe, read-only media file discovery."""

from __future__ import annotations

import os
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

IMAGE_EXTENSIONS = frozenset({
    ".jpg", ".jpeg", ".nef", ".cr2", ".cr3", ".arw", ".raf", ".orf",
    ".rw2", ".dng", ".heic", ".heif", ".tif", ".tiff", ".png", ".bmp",
    ".gif", ".webp",
})
VIDEO_EXTENSIONS = frozenset({".mov", ".mp4", ".m4v", ".avi", ".mkv"})
RAW_EXTENSIONS = frozenset({".nef", ".cr2", ".cr3", ".arw", ".raf", ".orf", ".rw2", ".dng"})
EXCLUDED_DIRECTORY_NAMES = frozenset({".photo-archive-manager"})


class RootUnavailableError(RuntimeError):
    """Raised when a registered scan root is not currently accessible."""


class ScanIncompleteError(RuntimeError):
    """Raised when filesystem errors prevent a complete inventory scan."""


@dataclass(frozen=True, slots=True)
class FileCandidate:
    """A point-in-time, read-only observation of a media file."""

    volume_id: str
    relative_path: Path
    absolute_path: Path
    filename: str
    extension: str
    media_kind: str
    format_family: str
    size_bytes: int
    mtime_ns: int


class ReadOnlyFilesystemScanner:
    """Walk a selected root without following symlinks or changing source data.

    Any directory traversal or supported-media stat error fails the scan. This
    deliberately prefers an incomplete/failed job over a misleadingly complete
    inventory that silently omits inaccessible files.
    """

    def scan(
        self,
        volume_id: str,
        root: Path,
        *,
        checkpoint: str | None = None,
    ) -> Iterator[FileCandidate]:
        root = root.expanduser().resolve(strict=False)
        if not root.is_dir():
            raise RootUnavailableError(f"Scan root is unavailable: {root}")
        try:
            root_stat = root.stat()
        except OSError as exc:
            raise RootUnavailableError(f"Cannot inspect scan root {root}: {exc}") from exc

        checkpoint_reached = checkpoint is None
        checkpoint_seen = checkpoint is None

        def raise_walk_error(error: OSError) -> None:
            raise ScanIncompleteError(
                f"Cannot traverse directory {getattr(error, 'filename', None) or root}: {error}"
            ) from error

        try:
            for directory, dirnames, filenames in os.walk(
                root, topdown=True, followlinks=False, onerror=raise_walk_error
            ):
                current = Path(directory)
                dirnames[:] = sorted(
                    name for name in dirnames
                    if name not in EXCLUDED_DIRECTORY_NAMES
                    and not (current / name).is_symlink()
                )
                for filename in sorted(filenames):
                    absolute_path = current / filename
                    # macOS writes AppleDouble metadata sidecars (._name.ext) on
                    # filesystems that cannot store resource forks. They are not media.
                    if filename.startswith("._"):
                        continue
                    extension = absolute_path.suffix.lower()
                    if extension in IMAGE_EXTENSIONS:
                        media_kind = "image"
                        format_family = "raw" if extension in RAW_EXTENSIONS else "image"
                    elif extension in VIDEO_EXTENSIONS:
                        media_kind, format_family = "video", "video"
                    else:
                        continue
                    relative_path = absolute_path.relative_to(root)
                    relative_key = relative_path.as_posix()
                    if not checkpoint_reached:
                        if relative_key == checkpoint:
                            checkpoint_reached = True
                            checkpoint_seen = True
                        continue
                    try:
                        if absolute_path.is_symlink():
                            continue
                        stat = absolute_path.stat(follow_symlinks=False)
                    except OSError as exc:
                        raise ScanIncompleteError(
                            f"Cannot inspect media file {relative_path}: {exc}"
                        ) from exc
                    yield FileCandidate(
                        volume_id=volume_id,
                        relative_path=relative_path,
                        absolute_path=absolute_path,
                        filename=filename,
                        extension=extension,
                        media_kind=media_kind,
                        format_family=format_family,
                        size_bytes=stat.st_size,
                        mtime_ns=stat.st_mtime_ns,
                    )
        except ScanIncompleteError:
            raise
        except OSError as exc:
            raise ScanIncompleteError(f"Filesystem scan failed: {exc}") from exc

        if not checkpoint_seen:
            raise ScanIncompleteError(
                f"Resume checkpoint was not found in the current scan: {checkpoint}"
            )

        try:
            final_root_stat = root.stat()
        except OSError as exc:
            raise RootUnavailableError(f"Scan root became unavailable: {root}") from exc
        if final_root_stat.st_dev != root_stat.st_dev:
            raise RootUnavailableError(
                f"Scan root device changed during scan; the volume may have been unmounted: {root}"
            )
