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
EXCLUDED_DIRECTORY_NAMES = frozenset({".photo-archive-manager"})


class RootUnavailableError(RuntimeError):
    """Raised when a registered scan root is not currently accessible."""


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
    """Walk a selected root without following symlinks or changing source data."""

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

        checkpoint_path = root / checkpoint if checkpoint else None
        resume_marker_exists = checkpoint_path is not None and checkpoint_path.is_file()
        checkpoint_reached = not resume_marker_exists

        for directory, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
            current = Path(directory)
            dirnames[:] = sorted(
                name for name in dirnames
                if name not in EXCLUDED_DIRECTORY_NAMES
                and not (current / name).is_symlink()
            )
            for filename in sorted(filenames):
                absolute_path = current / filename
                if absolute_path.is_symlink():
                    continue
                extension = absolute_path.suffix.lower()
                if extension in IMAGE_EXTENSIONS:
                    media_kind = "image"
                    format_family = "raw" if extension in {
                        ".nef", ".cr2", ".cr3", ".arw", ".raf", ".orf", ".rw2", ".dng"
                    } else "image"
                elif extension in VIDEO_EXTENSIONS:
                    media_kind, format_family = "video", "video"
                else:
                    continue
                try:
                    stat = absolute_path.stat(follow_symlinks=False)
                except OSError:
                    continue
                relative_path = absolute_path.relative_to(root)
                relative_key = relative_path.as_posix()
                if not checkpoint_reached:
                    if relative_key == checkpoint:
                        checkpoint_reached = True
                    continue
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
