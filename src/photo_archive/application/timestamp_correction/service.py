"""Virtual, reversible camera timestamp corrections; source files are never modified."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import PurePosixPath

from sqlalchemy import DateTime, Integer, String, select
from sqlalchemy.orm import Mapped, mapped_column

from photo_archive.application.metadata.service import (
    MediaCameraMetadataRecord,
    MediaMetadataRecord,
)
from photo_archive.infrastructure.database.catalog import Base, InventoryCatalog, MediaFileRecord


class TimestampCorrectionRuleRecord(Base):
    """A reversible, camera-scoped timestamp offset rule."""

    __tablename__ = "timestamp_correction_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    volume_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    folder_prefix: Mapped[str] = mapped_column(String(4096), nullable=False)
    filename_prefix: Mapped[str] = mapped_column(String(255), nullable=False)
    start_number: Mapped[int] = mapped_column(Integer, nullable=False)
    end_number: Mapped[int] = mapped_column(Integer, nullable=False)
    offset_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    camera_make: Mapped[str] = mapped_column(String(128), nullable=False)
    camera_model: Mapped[str] = mapped_column(String(128), nullable=False)
    camera_serial_number: Mapped[str] = mapped_column(String(256), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


@dataclass(frozen=True, slots=True)
class TimestampCorrectionCandidate:
    media_file_id: int
    relative_path: str
    original_timestamp: str
    corrected_timestamp: str


@dataclass(frozen=True, slots=True)
class TimestampCorrectionPreview:
    candidates: tuple[TimestampCorrectionCandidate, ...]
    conflicts: tuple[str, ...]


def _matches_filename(filename: str, prefix: str, start: int, end: int) -> bool:
    stem = PurePosixPath(filename).stem
    match = re.fullmatch(rf"{re.escape(prefix)}(\d+)", stem, flags=re.IGNORECASE)
    if match is None:
        return False
    number = int(match.group(1))
    return start <= number <= end


def _rule_matches_path(rule: TimestampCorrectionRuleRecord, relative_path: str) -> bool:
    path = PurePosixPath(relative_path)
    parent = path.parent.as_posix()
    return (
        (not rule.folder_prefix or parent == rule.folder_prefix.rstrip("/"))
        and _matches_filename(path.name, rule.filename_prefix, rule.start_number, rule.end_number)
    )


def preview_timestamp_correction(
    catalog: InventoryCatalog,
    *,
    volume_id: str,
    folder_prefix: str,
    filename_prefix: str,
    start_number: int,
    end_number: int,
    offset_seconds: int,
    camera_serial_number: str,
    exclude_rule_id: int | None = None,
) -> TimestampCorrectionPreview:
    """Preview exact camera/file scope and detect overlap with active rules."""
    if start_number < 0 or end_number < start_number:
        raise ValueError("Filename number range is invalid.")
    if not camera_serial_number.strip():
        raise ValueError("A camera serial number is required for a bulk correction.")

    with catalog.session() as session:
        rows = session.execute(
            select(
                MediaFileRecord.id,
                MediaFileRecord.relative_path,
                MediaFileRecord.filename,
                MediaMetadataRecord.capture_datetime,
                MediaCameraMetadataRecord.camera_make,
                MediaCameraMetadataRecord.camera_model,
                MediaCameraMetadataRecord.camera_serial_number,
            )
            .join(MediaMetadataRecord, MediaMetadataRecord.media_file_id == MediaFileRecord.id)
            .join(MediaCameraMetadataRecord, MediaCameraMetadataRecord.media_file_id == MediaFileRecord.id)
            .where(
                MediaFileRecord.volume_id == volume_id,
                MediaMetadataRecord.status == "found",
                MediaMetadataRecord.capture_datetime.is_not(None),
                MediaCameraMetadataRecord.camera_serial_number == camera_serial_number,
            )
        ).all()
        active_rules = session.scalars(
            select(TimestampCorrectionRuleRecord).where(
                TimestampCorrectionRuleRecord.volume_id == volume_id,
                TimestampCorrectionRuleRecord.status == "active",
            )
        ).all()
        if exclude_rule_id is not None:
            active_rules = [rule for rule in active_rules if rule.id != exclude_rule_id]

    candidates: list[TimestampCorrectionCandidate] = []
    conflicts: list[str] = []
    for row in rows:
        if not _matches_filename(row.filename, filename_prefix, start_number, end_number):
            continue
        if PurePosixPath(row.relative_path).parent.as_posix() != folder_prefix.rstrip("/"):
            continue
        original = datetime.fromisoformat(row.capture_datetime)
        corrected = original + timedelta(seconds=offset_seconds)
        candidates.append(
            TimestampCorrectionCandidate(
                media_file_id=row.id,
                relative_path=row.relative_path,
                original_timestamp=original.isoformat(timespec="seconds"),
                corrected_timestamp=corrected.isoformat(timespec="seconds"),
            )
        )
        for rule in active_rules:
            if _rule_matches_path(rule, row.relative_path):
                conflicts.append(f"{row.relative_path} already matches active rule #{rule.id}")

    return TimestampCorrectionPreview(tuple(sorted(candidates, key=lambda item: item.relative_path)), tuple(sorted(set(conflicts))))


def apply_timestamp_correction(
    catalog: InventoryCatalog,
    *,
    name: str,
    volume_id: str,
    folder_prefix: str,
    filename_prefix: str,
    start_number: int,
    end_number: int,
    offset_seconds: int,
    camera_make: str,
    camera_model: str,
    camera_serial_number: str,
) -> int:
    """Persist a virtual rule after validating that its scope has no active overlap."""
    preview = preview_timestamp_correction(
        catalog,
        volume_id=volume_id,
        folder_prefix=folder_prefix,
        filename_prefix=filename_prefix,
        start_number=start_number,
        end_number=end_number,
        offset_seconds=offset_seconds,
        camera_serial_number=camera_serial_number,
    )
    if not preview.candidates:
        raise ValueError("No catalogued photos match this camera and filename scope.")
    if preview.conflicts:
        raise ValueError("Correction overlaps an active rule; disable or resolve the existing rule first.")

    from datetime import UTC

    with catalog.session() as session, session.begin():
        rule = TimestampCorrectionRuleRecord(
            name=name,
            volume_id=volume_id,
            folder_prefix=folder_prefix,
            filename_prefix=filename_prefix,
            start_number=start_number,
            end_number=end_number,
            offset_seconds=offset_seconds,
            camera_make=camera_make,
            camera_model=camera_model,
            camera_serial_number=camera_serial_number,
            status="active",
            created_at=datetime.now(UTC),
        )
        session.add(rule)
        session.flush()
        return rule.id


def update_timestamp_correction_offset(
    catalog: InventoryCatalog, rule_id: int, offset_seconds: int
) -> None:
    """Update an active rule in place after an explicit preview; source metadata is untouched."""
    with catalog.session() as session, session.begin():
        rule = session.get(TimestampCorrectionRuleRecord, rule_id)
        if rule is None:
            raise ValueError(f"Unknown timestamp correction rule: {rule_id}")
        if rule.status != "active":
            raise ValueError("Only an active correction rule can be adjusted.")
        rule.offset_seconds = offset_seconds


def disable_timestamp_correction(catalog: InventoryCatalog, rule_id: int) -> None:
    """Undo a virtual correction by disabling its rule; originals remain unchanged."""
    from datetime import UTC

    with catalog.session() as session, session.begin():
        rule = session.get(TimestampCorrectionRuleRecord, rule_id)
        if rule is None:
            raise ValueError(f"Unknown timestamp correction rule: {rule_id}")
        if rule.status == "active":
            rule.status = "disabled"
            rule.disabled_at = datetime.now(UTC)


def corrected_timestamp_for_file(catalog: InventoryCatalog, media_file_id: int) -> str | None:
    """Return original capture time plus the one active matching virtual rule."""
    with catalog.session() as session:
        row = session.execute(
            select(MediaFileRecord.relative_path, MediaFileRecord.volume_id, MediaMetadataRecord.capture_datetime)
            .join(MediaMetadataRecord, MediaMetadataRecord.media_file_id == MediaFileRecord.id)
            .where(MediaFileRecord.id == media_file_id)
        ).one_or_none()
        if row is None or row.capture_datetime is None:
            return None
        rules = session.scalars(
            select(TimestampCorrectionRuleRecord).where(
                TimestampCorrectionRuleRecord.volume_id == row.volume_id,
                TimestampCorrectionRuleRecord.status == "active",
            )
        ).all()

    matching = [rule for rule in rules if _rule_matches_path(rule, row.relative_path)]
    if len(matching) > 1:
        raise ValueError("Multiple active timestamp correction rules match this file.")
    original = datetime.fromisoformat(row.capture_datetime)
    if not matching:
        return original.isoformat(timespec="seconds")
    return (original + timedelta(seconds=matching[0].offset_seconds)).isoformat(timespec="seconds")


def corrected_timestamps_for_volume(
    catalog: InventoryCatalog, volume_id: str
) -> dict[int, tuple[str | None, str | None]]:
    """Return original and effective capture timestamps for every file in a volume."""
    with catalog.session() as session:
        rows = session.execute(
            select(
                MediaFileRecord.id,
                MediaFileRecord.relative_path,
                MediaMetadataRecord.capture_datetime,
            )
            .outerjoin(
                MediaMetadataRecord,
                MediaMetadataRecord.media_file_id == MediaFileRecord.id,
            )
            .where(MediaFileRecord.volume_id == volume_id)
        ).all()
        rules = session.scalars(
            select(TimestampCorrectionRuleRecord).where(
                TimestampCorrectionRuleRecord.volume_id == volume_id,
                TimestampCorrectionRuleRecord.status == "active",
            )
        ).all()

    result: dict[int, tuple[str | None, str | None]] = {}
    for row in rows:
        original_value = row.capture_datetime
        if original_value is None:
            result[row.id] = (None, None)
            continue
        original = datetime.fromisoformat(original_value)
        matching = [
            rule for rule in rules if _rule_matches_path(rule, row.relative_path)
        ]
        if len(matching) > 1:
            raise ValueError(
                f"Multiple active timestamp correction rules match {row.relative_path}"
            )
        effective = original
        if matching:
            effective += timedelta(seconds=matching[0].offset_seconds)
        result[row.id] = (
            original.isoformat(timespec="seconds"),
            effective.isoformat(timespec="seconds"),
        )
    return result
