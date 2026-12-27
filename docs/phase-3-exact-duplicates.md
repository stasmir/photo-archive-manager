# Phase 3 — Exact duplicate detection

## Behaviour

- Hashes catalogued image and video files with SHA-256.
- Reads files in 8 MiB chunks; whole media files are never loaded into memory.
- Persists each hash separately in the additive `media_hashes` table, keyed by the inventory row.
- Skips a previously hashed file when its current size and modification timestamp still match the stored observation.
- Refuses to treat a file as current when its size or modification timestamp differs from the last inventory scan. Re-scan the volume before hashing that changed file.
- Checks size and modification timestamp again after hashing to detect changes during the read.
- Groups files only when their SHA-256 digests match. Equal filenames, dates, sizes, or EXIF values are not sufficient.

## Safety

Hashing opens source files for reading only. It does not rename, move, edit, or delete files. Duplicate groups are review candidates, not deletion instructions. No keeper is selected automatically. RAW and JPEG files are not paired or merged by this phase; byte-identical files may appear in the same exact-duplicate group regardless of extension.

## Storage

The `media_hashes` table is additive and is created by the current SQLAlchemy catalog bootstrap. It stores the digest, file size, modification timestamp, status, error (if any), and hash observation time. Existing inventory rows are not rewritten. A formal Alembic migration should be added when the project moves from bootstrap schema creation to managed schema upgrades.

## Limitations

- The current UI runs hashing for one selected volume at a time.
- Hashes are skipped when catalogued size/mtime match; use the force parameter in the application API to recalculate.
- Size and mtime are used only to decide whether a prior hash can be reused or whether a rescan is needed. They never establish duplicate identity.
- A real multi-disk duplicate group can be shown by calling `find_exact_duplicates(catalog)` after hashing the relevant mounted volumes.
