# Phase 6 — Backup and archive integrity

## Catalog backup

Use the SQLite online backup API to create a consistent snapshot, including committed WAL content. The backup is first written to a temporary file in the destination directory and checked with `PRAGMA integrity_check`. Only a passing backup is atomically moved into its final location.

The backup result includes its path, byte size, and SHA-256 digest. The destination must not be the live catalog path. Store backups on a different physical device from the catalog where practical.

Example:

```python
from pathlib import Path

from photo_archive.infrastructure.database.backup import backup_catalog
from photo_archive.infrastructure.database.catalog import InventoryCatalog

catalog = InventoryCatalog(Path("~/Library/Application Support/Photo Archive Manager/catalog.sqlite3"))
result = backup_catalog(catalog, Path("/Volumes/BackupDrive/photo-archive-catalog.sqlite3"))
print(result.path, result.size_bytes, result.sha256)
```

## Media verification

Media verification is independent of the hash-generation step. It re-reads each file with a successful stored SHA-256 baseline and compares the digest. It also checks inventory and hash size/mtime observations before reading and checks for changes during the read.

Files without a successful baseline, files missing or unreadable, changed files, and digest mismatches are reported separately. Verification is read-only and does not update catalog records or source files.

Example:

```python
from photo_archive.application.backup.verification import verify_volume

report = verify_volume(catalog, "photo-disk-01")
print(report.checked, report.verified)
for issue in report.issues:
    print(issue.status, issue.relative_path, issue.detail)
```

## Recovery drill

1. Create a catalog backup on a separate physical device.
2. Confirm the returned SHA-256 and run `check_catalog_integrity(backup_path)`; expected output is `ok`.
3. Restore by copying the backup to a new location (never overwrite the live catalog during the drill).
4. Open the restored copy with `InventoryCatalog` and compare volume and media counts.
5. Run media verification against connected source volumes after a successful SHA-256 baseline exists.
6. Keep the original catalog and all source media unchanged until the restore and verification results have been reviewed.

A catalog backup protects the inventory database, not the photo/video files themselves. Maintain separate media backups.
