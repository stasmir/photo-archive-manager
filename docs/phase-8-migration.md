# Phase 8 — Safe migration (initial increment)

## Workflow

1. Inventory and SHA-256 hash the source volume.
2. Build a dry-run migration plan for a destination on a different physical device.
3. Resolve all plan issues: missing hash baselines, changed or unavailable source files, destination collisions, unsafe paths, or insufficient capacity.
4. Review the complete plan.
5. Explicitly approve execution by calling `execute_migration(plan, approved=True)`.
6. Each file is copied to a temporary file in its destination directory, streamed through SHA-256, checked against the stored baseline, and atomically published without replacing an existing destination.
7. Review the result. Source files remain untouched.

## API

```python
from pathlib import Path

from photo_archive.application.migration.service import execute_migration, plan_migration

plan = plan_migration(catalog, "photo-disk-01", Path("/Volumes/ArchiveBackup"))
for item in plan.items:
    print(item.status, item.relative_path, item.detail)
print(plan.total_bytes, plan.available_bytes, plan.ready)

# Only after reviewing the complete dry-run plan:
result = execute_migration(plan, approved=True)
print(result.copied, result.failed_path, result.error)
```

## Safety and limitations

- The source must have a successful SHA-256 baseline matching its current inventory observation.
- Destination paths preserve source-relative paths.
- Existing destination files are never overwritten.
- Copying is streamed; large media files are not loaded into memory.
- A copied file is published only after its SHA-256 matches the baseline.
- Source files are never renamed or deleted.
- If a later file fails, earlier verified copies remain in place and are reported. Re-run planning to account for those destination collisions.
- This increment has no persistent migration journal or dashboard UI yet. It does not automatically resume interrupted copies.
- The dry-run planner checks available capacity, but available space can change before execution.
- Use a destination on a separate physical device. The application does not yet prove physical-device independence.
- A successful copy is not a substitute for an independent backup and restore test.
