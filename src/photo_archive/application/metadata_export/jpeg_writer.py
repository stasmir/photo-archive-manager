"""Collision-safe JPEG export with EXIF write-back verification."""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import piexif
from PIL import Image
from sqlalchemy import select

from photo_archive.application.metadata_export.service import (
    MetadataExportFileRecord,
    MetadataExportJobRecord,
    MetadataExportPlan,
)
from photo_archive.infrastructure.database.catalog import InventoryCatalog

_CHUNK_SIZE = 8 * 1024 * 1024
_SUPPORTED_SUFFIXES = {".jpg", ".jpeg"}
_WRITER_NAME = "piexif"
_WRITER_VERSION = piexif.VERSION
# Explicit policy: update DateTimeOriginal, and update DateTimeDigitized /
# Image DateTime only when those tags already exist. Never alter GPS, MakerNotes,
# orientation, thumbnails, or unrelated metadata intentionally.
_DATE_TAGS = (
    ("Exif", piexif.ExifIFD.DateTimeOriginal, "EXIF DateTimeOriginal", True),
    ("Exif", piexif.ExifIFD.DateTimeDigitized, "EXIF DateTimeDigitized", False),
    ("0th", piexif.ImageIFD.DateTime, "Image DateTime", False),
)


def _has_symlink_component(path: Path, root: Path) -> bool:
    current = root
    for part in path.relative_to(root).parts:
        current = current / part
        if current.is_symlink():
            return True
    return False


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(_CHUNK_SIZE):
            digest.update(chunk)
    return digest.hexdigest()


def _exif_timestamp(value: str) -> bytes:
    """Convert a naive ISO capture timestamp to EXIF wall-clock format."""
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is not None:
        raise ValueError("Timezone-aware timestamps are not supported by this JPEG writer.")
    return parsed.strftime("%Y:%m:%d %H:%M:%S").encode("ascii")


def _image_content_fingerprint(path: Path) -> tuple[tuple[int, int], str, str]:
    """Hash decoded pixel content, independent of EXIF container changes."""
    with Image.open(path) as image:
        image.load()
        digest = hashlib.sha256(image.tobytes()).hexdigest()
        return image.size, image.mode, digest


def _write_and_verify_jpeg(source: Path, temporary: Path, corrected: str) -> tuple[str, ...]:
    """Copy source, update capture-time tags, and verify image/EXIF preservation."""
    if source.suffix.lower() not in _SUPPORTED_SUFFIXES:
        raise ValueError(f"Unsupported metadata export format: {source.suffix or '(no extension)'}")

    source_image_fingerprint = _image_content_fingerprint(source)
    shutil.copyfile(source, temporary)
    exif = piexif.load(str(temporary))
    original_maker_note = exif["Exif"].get(piexif.ExifIFD.MakerNote)
    original_subsecond = exif["Exif"].get(piexif.ExifIFD.SubSecTimeOriginal)
    corrected_bytes = _exif_timestamp(corrected)
    changed: list[str] = []
    for ifd_name, tag_id, display_name, required in _DATE_TAGS:
        if required or tag_id in exif[ifd_name]:
            exif[ifd_name][tag_id] = corrected_bytes
            changed.append(display_name)

    encoded = piexif.dump(exif)
    piexif.insert(encoded, str(temporary))

    reopened = piexif.load(str(temporary))
    for ifd_name, tag_id, display_name, required in _DATE_TAGS:
        if display_name in changed and reopened[ifd_name].get(tag_id) != corrected_bytes:
            raise OSError(f"Read-back verification failed for {display_name}.")

    if reopened["Exif"].get(piexif.ExifIFD.MakerNote) != original_maker_note:
        raise OSError("MakerNote preservation verification failed.")
    if reopened["Exif"].get(piexif.ExifIFD.SubSecTimeOriginal) != original_subsecond:
        raise OSError("Subsecond timestamp preservation verification failed.")
    if _image_content_fingerprint(temporary) != source_image_fingerprint:
        raise OSError("JPEG decoded image content changed during metadata export.")
    return tuple(changed)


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
def execute_corrected_metadata_export(
    plan: MetadataExportPlan,
    catalog: InventoryCatalog,
    *,
    approved: bool = False,
) -> tuple[Path, ...]:
    """Export verified JPEG copies after explicit approval; never modify sources."""
    if not approved:
        raise PermissionError("Metadata export requires explicit approval (approved=True).")
    if not plan.ready:
        raise ValueError("Export plan is blocked; resolve every issue and plan again.")
    if not plan.source_root.is_dir():
        raise FileNotFoundError(f"Source volume is not mounted: {plan.source_root}")

    with catalog.session() as session:
        job = session.get(MetadataExportJobRecord, plan.job_id)
        if job is None or job.status != "planned":
            raise ValueError("Export journal is missing or is not in planned state.")
        entries = session.scalars(
            select(MetadataExportFileRecord)
            .where(MetadataExportFileRecord.job_id == plan.job_id)
            .order_by(MetadataExportFileRecord.relative_path)
        ).all()
        journal_items = {
            entry.relative_path: (
                entry.source_sha256,
                entry.corrected_timestamp,
                entry.destination_path,
                entry.status,
            )
            for entry in entries
        }

    if len(journal_items) != len(plan.items):
        raise ValueError("Export journal does not match the supplied plan.")

    now = datetime.now(UTC)
    with catalog.session() as session, session.begin():
        job = session.get(MetadataExportJobRecord, plan.job_id)
        assert job is not None
        job.status = "running"
        job.updated_at = now

    published: list[Path] = []
    try:
        current_relative_path: str | None = None
        for item in plan.items:
            current_relative_path = item.relative_path
            expected_hash, corrected, destination_text, journal_status = journal_items[item.relative_path]
            if journal_status == "verified":
                continue
            if journal_status != "ready":
                raise ValueError(f"Journal item is not ready: {item.relative_path}")
            source = item.source_path
            destination = Path(destination_text)
            temporary: Path | None = None
            try:
                if source.suffix.lower() not in _SUPPORTED_SUFFIXES:
                    raise ValueError(f"Unsupported metadata export format: {source.suffix}")
                if _has_symlink_component(source, plan.source_root) or not source.is_file():
                    raise OSError("Source path is no longer a regular, non-symlink file.")
                if _sha256(source) != expected_hash:
                    raise OSError("Source SHA-256 changed after export planning.")
                if destination.exists() or destination.is_symlink():
                    raise FileExistsError(f"Refusing to overwrite destination: {destination}")
                destination.parent.mkdir(parents=True, exist_ok=True)
                if _has_symlink_component(destination, plan.destination_root):
                    raise OSError("Destination path contains a symlink.")
                fd, name = tempfile.mkstemp(
                    prefix=f".{destination.name}.", suffix=".partial", dir=destination.parent
                )
                os.close(fd)
                temporary = Path(name)
                changed = _write_and_verify_jpeg(source, temporary, corrected)
                if _sha256(source) != expected_hash:
                    raise OSError("Source changed while the JPEG copy was being prepared.")
                output_hash = _sha256(temporary)
                _publish_without_overwrite(temporary, destination)
                temporary.unlink(missing_ok=True)
                temporary = None
                if _sha256(destination) != output_hash:
                    destination.unlink(missing_ok=True)
                    raise OSError("Published JPEG failed output SHA-256 read-back verification.")

                published.append(destination)
                with catalog.session() as session, session.begin():
                    record = session.scalar(
                        select(MetadataExportFileRecord).where(
                            MetadataExportFileRecord.job_id == plan.job_id,
                            MetadataExportFileRecord.relative_path == item.relative_path,
                        )
                    )
                    assert record is not None
                    record.status = "verified"
                    record.output_sha256 = output_hash
                    record.metadata_tags_changed = ", ".join(changed)
                    record.verification_result = (
                        f"{_WRITER_NAME} {_WRITER_VERSION}; EXIF read-back and "
                        "output SHA-256 verified"
                    )
                    record.updated_at = datetime.now(UTC)
                    record.error = None
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
    except Exception as exc:
        with catalog.session() as session, session.begin():
            job = session.get(MetadataExportJobRecord, plan.job_id)
            if job is not None:
                job.status = "failed"
                job.updated_at = datetime.now(UTC)
                job.error_summary = f"{type(exc).__name__}: {exc}"[:2000]
            record = session.scalar(
                select(MetadataExportFileRecord).where(
                    MetadataExportFileRecord.job_id == plan.job_id,
                    MetadataExportFileRecord.relative_path == current_relative_path,
                )
            ) if current_relative_path is not None else None
            if record is not None:
                record.status = "failed"
                record.error = f"{type(exc).__name__}: {exc}"[:2000]
                record.updated_at = datetime.now(UTC)
        raise

    with catalog.session() as session, session.begin():
        job = session.get(MetadataExportJobRecord, plan.job_id)
        assert job is not None
        job.status = "completed"
        job.updated_at = datetime.now(UTC)
        job.completed_at = job.updated_at
        job.error_summary = None
    return tuple(published)
