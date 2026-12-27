# Photo Archive Manager

Local-first macOS application for cataloguing, deduplicating, browsing, and safely migrating photo/video archives.

## Approved baseline
- Platform: macOS Apple Silicon; initial target MacBook Pro M1 Max, 32 GB RAM.
- Camera validation: Nikon D300 NEF.
- Collection: approximately 2–5 TB across 10+ removable disks.
- UI: English, local web application.
- Catalog: SQLite on the primary archive disk, adjacent to the archive.
- Duplicate workflow: exact duplicates first, visually similar candidates second.
- Migration: copy → verify → manual approval. Never delete source files.
- Source control: private GitHub repository.
- Network: bind to 127.0.0.1; no telemetry or cloud image processing.

## Non-negotiable safety rules
1. Scanning and analysis are read-only.
2. No automatic deletion, renaming, or source modification.
3. A disconnected volume is offline, not empty; absence is not deletion.
4. Filename, size, timestamps, and EXIF alone do not prove byte identity.
5. Perceptual similarity is a human-review candidate, not proof of duplication.
6. RAW+JPEG is a relationship, not an exact-duplicate group.
7. Migration copies, verifies, then requests manual approval. Approval never deletes source.

## Contributor entry point
Read `AGENTS.md`, `CONTRIBUTING.md`, and all documents under `docs/` before coding.

This package is an approved specification and repository scaffold, not a completed application.
