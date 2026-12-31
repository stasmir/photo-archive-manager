"""Small SQLite-backed inventory catalog using SQLAlchemy."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    create_engine,
    select,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from photo_archive.infrastructure.filesystem.scanner import FileCandidate


class Base(DeclarativeBase):
    pass


class VolumeRecord(Base):
    __tablename__ = "volumes"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    volume_name: Mapped[str] = mapped_column(String(255), default="")
    mount_path_last_seen: Mapped[str] = mapped_column(String(2048))
    status: Mapped[str] = mapped_column(String(16), default="unknown")
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ScanRootRecord(Base):
    """A selected directory is an independent inventory scope within a volume."""

    __tablename__ = "scan_roots"
    __table_args__ = (UniqueConstraint("volume_id", "root_path", name="uq_scan_root_volume_path"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    volume_id: Mapped[str] = mapped_column(ForeignKey("volumes.id"), index=True)
    root_path: Mapped[str] = mapped_column(String(2048))
    status: Mapped[str] = mapped_column(String(16), default="unknown")
    last_completed_scan_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ScanJobRecord(Base):
    __tablename__ = "scan_jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    volume_id: Mapped[str] = mapped_column(ForeignKey("volumes.id"), index=True)
    root_path: Mapped[str] = mapped_column(String(2048))
    root_id: Mapped[str] = mapped_column(ForeignKey("scan_roots.id"), index=True)
    status: Mapped[str] = mapped_column(String(16), default="running")
    files_seen: Mapped[int] = mapped_column(Integer, default=0)
    files_processed: Mapped[int] = mapped_column(Integer, default=0)
    last_checkpoint: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_summary: Mapped[str | None] = mapped_column(String(2000), nullable=True)


class MediaFileRecord(Base):
    __tablename__ = "media_files"
    __table_args__ = (UniqueConstraint("root_id", "relative_path", name="uq_media_root_path"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    volume_id: Mapped[str] = mapped_column(ForeignKey("volumes.id"), index=True)
    root_id: Mapped[str | None] = mapped_column(ForeignKey("scan_roots.id"), index=True, nullable=True)
    relative_path: Mapped[str] = mapped_column(String(4096))
    filename: Mapped[str] = mapped_column(String(1024))
    extension: Mapped[str] = mapped_column(String(32), index=True)
    media_kind: Mapped[str] = mapped_column(String(16))
    format_family: Mapped[str] = mapped_column(String(32))
    size_bytes: Mapped[int] = mapped_column(Integer)
    mtime_ns: Mapped[int] = mapped_column(Integer)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_scanned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_job_id: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    file_status: Mapped[str] = mapped_column(String(16), default="present", index=True)


class MediaHashRecord(Base):
    """SHA-256 observation tied to the inventory file version."""

    __tablename__ = "media_hashes"

    media_file_id: Mapped[int] = mapped_column(
        ForeignKey("media_files.id"), primary_key=True
    )
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    size_bytes: Mapped[int] = mapped_column(Integer)
    mtime_ns: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(32), index=True)
    error: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    hashed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class MediaPerceptualHashRecord(Base):
    """Perceptual hash observation for a raster image."""

    __tablename__ = "media_perceptual_hashes"

    media_file_id: Mapped[int] = mapped_column(
        ForeignKey("media_files.id"), primary_key=True
    )
    phash: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True)
    size_bytes: Mapped[int] = mapped_column(Integer)
    mtime_ns: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(32), index=True)
    error: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    hashed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SimilarityReviewRecord(Base):
    """Human review label for a perceptual candidate pair."""

    __tablename__ = "similarity_reviews"

    pair_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    left_volume_id: Mapped[str] = mapped_column(String(128), index=True)
    left_path: Mapped[str] = mapped_column(String(4096))
    right_volume_id: Mapped[str] = mapped_column(String(128), index=True)
    right_path: Mapped[str] = mapped_column(String(4096))
    left_phash: Mapped[str] = mapped_column(String(16))
    right_phash: Mapped[str] = mapped_column(String(16))
    label: Mapped[str] = mapped_column(String(32))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class MigrationJobRecord(Base):
    """Durable record of a planned or executed migration."""

    __tablename__ = "migration_jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    volume_id: Mapped[str] = mapped_column(ForeignKey("volumes.id"), index=True)
    source_root: Mapped[str] = mapped_column(String(2048))
    destination_root: Mapped[str] = mapped_column(String(2048))
    status: Mapped[str] = mapped_column(String(32), default="planned")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_summary: Mapped[str | None] = mapped_column(String(2000), nullable=True)


class MigrationFileRecord(Base):
    """Per-file migration journal entry; verified copies can be recognised on re-planning."""

    __tablename__ = "migration_files"
    __table_args__ = (UniqueConstraint("job_id", "relative_path", name="uq_migration_job_path"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("migration_jobs.id"), index=True)
    relative_path: Mapped[str] = mapped_column(String(4096))
    size_bytes: Mapped[int] = mapped_column(Integer)
    expected_sha256: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(32), index=True)
    destination_path: Mapped[str] = mapped_column(String(4096))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(String(2000), nullable=True)


class BackupSetRecord(Base):
    """Explicit mapping from one source volume to a mirrored backup directory."""

    __tablename__ = "backup_sets"
    __table_args__ = (
        UniqueConstraint("source_volume_id", "backup_root", name="uq_backup_source_root"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    source_volume_id: Mapped[str] = mapped_column(ForeignKey("volumes.id"), index=True)
    name: Mapped[str] = mapped_column(String(255), default="")
    backup_root: Mapped[str] = mapped_column(String(4096))
    status: Mapped[str] = mapped_column(String(32), default="registered")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BackupFileVerificationRecord(Base):
    """Latest verification result for one catalogued file in a backup set."""

    __tablename__ = "backup_file_verifications"
    __table_args__ = (
        UniqueConstraint("backup_set_id", "media_file_id", name="uq_backup_file_verification"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    backup_set_id: Mapped[str] = mapped_column(ForeignKey("backup_sets.id"), index=True)
    media_file_id: Mapped[int] = mapped_column(ForeignKey("media_files.id"), index=True)
    relative_path: Mapped[str] = mapped_column(String(4096))
    expected_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    observed_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(32), index=True)
    detail: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class InventoryCatalog:
    """Owns catalog sessions and idempotent inventory upserts."""

    def __init__(self, database_path: Path) -> None:
        database_path = database_path.expanduser().resolve()
        database_path.parent.mkdir(parents=True, exist_ok=True)
        self.engine = create_engine(f"sqlite:///{database_path}", future=True)
        self._sessions = sessionmaker(self.engine, expire_on_commit=False)
        from photo_archive.infrastructure.database.schema import upgrade_schema

        upgrade_schema(self.engine)

    def session(self) -> Session:
        return self._sessions()

    def register_volume(self, volume_id: str, mount_path: Path, name: str = "") -> None:
        now = datetime.now(UTC)
        with self._sessions.begin() as session:
            volume = session.get(VolumeRecord, volume_id)
            if volume is None:
                volume = VolumeRecord(
                    id=volume_id, volume_name=name, mount_path_last_seen=str(mount_path),
                    status="online", first_seen_at=now, last_seen_at=now,
                )
                session.add(volume)
            else:
                volume.volume_name = name or volume.volume_name
                volume.mount_path_last_seen = str(mount_path)
                volume.status = "online"
                volume.last_seen_at = now

    def start_or_resume_job(self, volume_id: str, root_path: Path) -> ScanJobRecord:
        """Start a fresh complete pass for one root; partial checkpoints cannot reconcile absence."""
        now = datetime.now(UTC)
        canonical_root = str(root_path.expanduser().resolve(strict=True))
        with self._sessions.begin() as session:
            root = session.scalar(
                select(ScanRootRecord).where(
                    ScanRootRecord.volume_id == volume_id,
                    ScanRootRecord.root_path == canonical_root,
                )
            )
            if root is None:
                root = ScanRootRecord(volume_id=volume_id, root_path=canonical_root, status="online")
                session.add(root)
                session.flush()
            else:
                root.status = "online"
            job = ScanJobRecord(
                volume_id=volume_id, root_id=root.id, root_path=canonical_root,
                status="running", files_seen=0, files_processed=0,
                last_checkpoint=None, started_at=now, updated_at=now,
            )
            session.add(job)
            session.flush()
            session.expunge(job)
            return job

    def save_candidate(self, job_id: str, candidate: FileCandidate) -> None:
        now = datetime.now(UTC)
        with self._sessions.begin() as session:
            job = session.get(ScanJobRecord, job_id)
            if job is None:
                raise ValueError(f"Unknown scan job: {job_id}")
            relative_path = candidate.relative_path.as_posix()
            record = session.scalar(
                select(MediaFileRecord).where(
                    MediaFileRecord.root_id == job.root_id,
                    MediaFileRecord.relative_path == relative_path,
                )
            )
            values = {
                "filename": candidate.filename, "extension": candidate.extension,
                "media_kind": candidate.media_kind, "format_family": candidate.format_family,
                "size_bytes": candidate.size_bytes, "mtime_ns": candidate.mtime_ns,
                "last_scanned_at": now, "last_seen_job_id": job_id, "file_status": "present",
            }
            if record is None:
                record = MediaFileRecord(
                    volume_id=candidate.volume_id, root_id=job.root_id,
                    relative_path=relative_path, first_seen_at=now, **values,
                )
                session.add(record)
            else:
                for key, value in values.items():
                    setattr(record, key, value)
            job.files_seen += 1
            job.files_processed += 1
            job.last_checkpoint = relative_path
            job.updated_at = now

    def finish_job(self, job_id: str, *, error: str | None = None) -> None:
        now = datetime.now(UTC)
        with self._sessions.begin() as session:
            job = session.get(ScanJobRecord, job_id)
            if job is None:
                raise ValueError(f"Unknown scan job: {job_id}")
            root = session.get(ScanRootRecord, job.root_id)
            job.status = "failed" if error else "completed"
            job.error_summary = error
            job.updated_at = now
            job.completed_at = now if error is None else None
            if root is not None:
                if error is None:
                    session.query(MediaFileRecord).filter(
                        MediaFileRecord.root_id == job.root_id,
                        MediaFileRecord.last_seen_job_id != job_id,
                    ).update({"file_status": "missing"}, synchronize_session=False)
                    root.status = "online"
                    root.last_completed_scan_at = now
                else:
                    root.status = "scan_failed"

    def export_rows(self, volume_id: str) -> list[dict[str, object]]:
        with self._sessions() as session:
            records = session.scalars(
                select(MediaFileRecord).where(MediaFileRecord.volume_id == volume_id, MediaFileRecord.file_status == "present")
                .order_by(MediaFileRecord.relative_path)
            ).all()
            return [
                {
                    "volume_id": row.volume_id, "root_id": row.root_id, "relative_path": row.relative_path,
                    "file_status": row.file_status,
                    "filename": row.filename, "extension": row.extension,
                    "media_kind": row.media_kind, "format_family": row.format_family,
                    "size_bytes": row.size_bytes, "mtime_ns": row.mtime_ns,
                }
                for row in records
            ]
