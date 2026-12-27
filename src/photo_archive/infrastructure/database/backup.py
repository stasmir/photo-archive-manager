"""Consistent, atomic SQLite catalog backups."""

from __future__ import annotations

import hashlib
import os
import sqlite3
import tempfile
from dataclasses import dataclass
from pathlib import Path

from photo_archive.infrastructure.database.catalog import InventoryCatalog


@dataclass(frozen=True, slots=True)
class CatalogBackupResult:
    path: Path
    size_bytes: int
    sha256: str


def backup_catalog(catalog: InventoryCatalog, destination: Path) -> CatalogBackupResult:
    """Create a transaction-consistent SQLite backup and atomically publish it.

    The SQLite online backup API includes committed data from WAL mode. The
    destination is replaced only after the temporary backup passes integrity_check.
    """
    source_name = catalog.engine.url.database
    if not source_name or source_name == ":memory:":
        raise ValueError("A file-backed catalog is required for backup.")

    source = Path(source_name).resolve()
    target = destination.expanduser().resolve()
    if source == target:
        raise ValueError("Backup destination must differ from the catalog database.")
    if not source.is_file():
        raise FileNotFoundError(f"Catalog database does not exist: {source}")

    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".tmp", dir=target.parent
    )
    os.close(fd)
    temporary = Path(temporary_name)

    try:
        with sqlite3.connect(source) as source_connection, sqlite3.connect(
            temporary
        ) as destination_connection:
            source_connection.backup(destination_connection)
            result = destination_connection.execute("PRAGMA integrity_check").fetchone()
            if result is None or result[0] != "ok":
                raise sqlite3.DatabaseError(f"Backup integrity check failed: {result}")

        digest = hashlib.sha256()
        with temporary.open("rb") as backup_file:
            for chunk in iter(lambda: backup_file.read(8 * 1024 * 1024), b""):
                digest.update(chunk)
        size_bytes = temporary.stat().st_size
        os.replace(temporary, target)
        return CatalogBackupResult(target, size_bytes, digest.hexdigest())
    finally:
        temporary.unlink(missing_ok=True)


def check_catalog_integrity(database_path: Path) -> str:
    """Return SQLite's integrity_check result for a catalog or backup."""
    path = database_path.expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(path)
    with sqlite3.connect(path) as connection:
        rows = connection.execute("PRAGMA integrity_check").fetchall()
    return "; ".join(str(row[0]) for row in rows)
