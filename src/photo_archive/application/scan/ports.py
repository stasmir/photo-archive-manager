"""Application-owned ports for the inventory scan use case."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Protocol


class ScanCandidate(Protocol):
    """Read-only file observation required by the scan persistence port."""

    volume_id: str
    relative_path: Path
    filename: str
    extension: str
    media_kind: str
    format_family: str
    size_bytes: int
    mtime_ns: int


class ScanJob(Protocol):
    id: str


class ScanCatalog(Protocol):
    """Persistence operations required by an inventory scan."""

    def register_volume(self, volume_id: str, mount_path: Path, name: str = "") -> None: ...

    def start_or_resume_job(self, volume_id: str, root_path: Path) -> ScanJob: ...

    def save_candidate(self, job_id: str, candidate: ScanCandidate) -> None: ...

    def finish_job(self, job_id: str, *, error: str | None = None) -> None: ...


class VolumeScanner(Protocol):
    """Read-only traversal adapter used by the scan application service."""

    def scan(self, volume_id: str, root: Path) -> Iterable[ScanCandidate]: ...
