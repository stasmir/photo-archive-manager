# Technical Specification — Photo Archive Manager

Status: approved implementation baseline  
Version: 1.0  
Date: 2026-12-27

## 1. Purpose and context

Build a local-first macOS application to inventory, catalogue, deduplicate, browse, and safely migrate photo/video collections spread across removable disks.

Initial user environment:
- More than 10 existing disks.
- Estimated 2–5 TB media.
- MacBook Pro M1 Max, 32 GB RAM.
- Nikon D300 producing NEF RAW.
- Ordinary filesystem folders preferred over proprietary photo libraries.
- Two destination disks planned: primary archive and independent backup.
- Drives connected only when needed.

The software must remain vendor-neutral and support additional camera models and formats through adapters.

## 2. Accepted architecture decisions

| ID | Decision | Approved choice |
|---|---|---|
| ADR-001 | UI language | English |
| ADR-002 | SQLite location | Primary archive disk, adjacent to archive |
| ADR-003 | Duplicate order | Exact first, visual similarity second |
| ADR-004 | Migration | Copy → verify → manual approval; never delete source |
| ADR-005 | Source control | Private GitHub repository |
| ADR-006 | Privacy | Local-first, localhost UI, no telemetry |

See `docs/adr/`.

## 3. Product principles
1. Local-first and private.
2. Non-destructive by default.
3. Exact identity and visual similarity are separate concepts.
4. Scans and long operations are resumable.
5. Camera support is adapter-based.
6. Final archive remains ordinary files and folders.
7. Human approval for migration decisions.

## 4. Scope

### v1.0 scope
- Register and inventory removable volumes and selected roots.
- Recursive read-only media scanning.
- Persistent, resumable scan jobs.
- Metadata and capture-time extraction.
- Nikon D300 NEF support as a mandatory validation target.
- Streaming SHA-256.
- Exact duplicate grouping.
- Preview generation and perceptual hashes for supported images.
- Similar-image candidate groups.
- RAW+JPEG pairing candidates.
- Browser, timeline, filters, CSV exports.
- Migration dry-run, copy, hash verification, manual approval.
- Backup and integrity verification.

### Out of scope for v1.0
- Automatic deletion or source cleanup.
- Editing media or metadata.
- Cloud upload or remote processing.
- Multi-user network server.
- Face recognition, semantic AI search, automatic event naming.
- Full RAW development workflow.
- NAS/RAID administration.
- Guaranteed support for untested proprietary RAW variants.

## 5. Supported formats

Images/RAW: JPG/JPEG, NEF, CR2, CR3, ARW, RAF, ORF, RW2, DNG, HEIC/HEIF, TIFF, PNG, BMP, GIF, WebP.

Video: MOV, MP4, M4V, AVI, MKV.

Capabilities are independent: recognition, metadata extraction, preview decoding, visual hashing, and video metadata may have different support levels. Video v1 requires inventory and exact hashing; thumbnails may be deferred.

## 6. Nikon D300 requirements

NEF from Nikon D300 is a mandatory compatibility target.

- Recognize `.NEF` case-insensitively.
- Extract metadata through ExifTool where available.
- Preserve original NEF bytes and Nikon MakerNotes as exposed by ExifTool.
- Capture model, capture timestamp, dimensions, orientation, exposure, ISO, focal length, and available lens/serial fields.
- Prefer embedded JPEG preview extraction.
- Use LibRaw/RawPy fallback where compatible.
- Unsupported compression or corrupt files must produce per-file errors, not abort a volume scan.
- Nominal D300 dimensions are 4288 × 2848, but always read dimensions from the file.
- Validate using real D300 NEF samples from the user's actual camera settings. Do not commit personal samples to GitHub.

## 7. Functional requirements

P0 = first usable release; P1 = next milestone; P2 = later.

| ID | Priority | Requirement |
|---|---|---|
| FR-001 | P0 | Register removable volumes and scan roots |
| FR-002 | P0 | Recursive read-only inventory |
| FR-003 | P0 | Resume interrupted scans |
| FR-004 | P0 | SQLite catalog |
| FR-005 | P0 | Basic metadata and capture date |
| FR-006 | P0 | Nikon D300 NEF recognition/metadata path |
| FR-007 | P0 | Streaming SHA-256 |
| FR-008 | P0 | Exact duplicate groups |
| FR-009 | P0 | Dashboard and volume inventory |
| FR-010 | P0 | CSV export |
| FR-011 | P0 | Structured logs and error reporting |
| FR-012 | P1 | Preview cache |
| FR-013 | P1 | pHash/dHash generation |
| FR-014 | P1 | Similar-image candidates |
| FR-015 | P1 | RAW+JPEG candidate pairing |
| FR-016 | P1 | Browser and timeline |
| FR-017 | P1 | Migration plan/copy/verify |
| FR-018 | P1 | Backup verification |
| FR-019 | P2 | Video thumbnails |
| FR-020 | P2 | Advanced filters/saved searches |

## 8. Metadata and date policy

Capture date precedence:
1. EXIF DateTimeOriginal with subsecond/timezone information where available.
2. Other explicitly supported capture-time fields.
3. Unknown date.

Filesystem timestamps must be displayed separately and must never silently become capture date. Preserve raw source values and normalized values where practical. Do not invent timezone data.

Metadata errors are non-fatal and recorded per file.

## 9. Duplicate detection

### Exact duplicates
- SHA-256 is authoritative for byte identity.
- Hash with streaming reads and bounded memory.
- Size may be a pre-filter, never proof.
- Store all observed paths/locations for identical content.
- Hash states: pending, complete, failed, skipped.
- No automatic keeper selection or deletion.

### Visual similarity
- Generate normalized previews for supported formats.
- Compute pHash and optionally dHash.
- Compare with Hamming distance and configurable thresholds.
- Calibrate thresholds against labeled fixtures.
- Similarity produces review candidates only.
- Crops, rotations, edits, compression, and exposure changes can affect scores.
- Record whether NEF preview came from embedded preview or RAW decoding.

### RAW+JPEG
A separate relationship, not a duplicate group. Evidence may include same stem/folder, close capture time, camera model, dimensions, and visual similarity. Store confidence and evidence. Never discard either file automatically.

## 10. Scanning and volume lifecycle
- Identify volumes by filesystem UUID/volume identifier where available.
- Mount path is an observation, not stable identity.
- Store name, filesystem, capacity, last seen, and online/offline status.
- Disconnected means offline, not empty.
- Only a completed scan of a mounted volume and selected root may confirm missing paths in that root.
- Persist checkpoints and resume jobs.
- Handle permission errors, unreadable files, unsupported formats, and file disappearance.
- Symlink traversal disabled by default.
- Hidden/system exclusions are configurable.
- Scanner never writes into source roots.

## 11. Migration policy

Strict sequence:
1. Select source records and destination.
2. Create dry-run plan.
3. Validate destination space and permissions.
4. Resolve collisions without overwriting.
5. Copy.
6. Hash destination and compare with source SHA-256.
7. Record result and report.
8. Request manual approval.

Approval accepts the copy only; it never authorizes source deletion. Source deletion is not implemented in v1.0.

Default layout: `PHOTO_ARCHIVE/<YYYY>/<YYYY-MM-DD>_<Event-or-Unsorted>/`. Unknown dates go to `Unknown_Date/`. Do not invent event names. Preserve filenames unless collision-safe suffixing is required.

## 12. Storage and backup
- Primary archive disk contains media archive and SQLite catalog.
- Catalog path: `PHOTO_ARCHIVE/.photo-archive-manager/catalog.sqlite3`.
- Hidden app directory excluded from media scanning.
- Preview cache stored outside source roots, preferably on Mac internal storage.
- Use SQLite WAL where appropriate and transaction-safe backup API.
- Back up catalog to Mac and/or independent backup disk.
- Backup disk is independent and normally disconnected.
- Media backup verified by hashes.
- UI distinguishes archive-copy status from backup status.

## 13. UI
English local web UI:
Dashboard, Volumes, Scan Jobs, Photo Browser, Timeline, Exact Duplicates, Similar Photos, RAW + JPEG Pairs, Migration, Integrity/Backup, Settings.

Long-running tasks use background workers and persisted progress. UI must not perform raw filesystem traversal or direct SQL.

## 14. Non-functional requirements
- macOS Apple Silicon first.
- Python 3.12+.
- Initial target 2–5 TB and 10+ removable disks.
- Stream hashing/copying; no whole-file memory loads.
- Bounded concurrency configurable.
- Target normal scan memory under 4 GB, subject to measurement.
- Core scan/duplicate features work offline.
- UI binds to 127.0.0.1.
- No telemetry.
- Structured rotating logs.
- Graceful disk-removal and interruption handling.
- Unit and integration tests for critical workflows.

Do not promise fixed scan throughput before benchmarking on actual disks.

## 15. Security
- No cloud upload or remote image processing.
- No telemetry by default.
- No LAN exposure by default.
- Avoid logging sensitive EXIF unnecessarily.
- Never commit personal media, GPS traces, serial numbers, paths, or secrets.
- Source roots read-only from the application's perspective.
- Destination writes only through explicit migration/backup operations.

## 16. v0.1 acceptance criteria
- Launches on Apple Silicon macOS.
- Registers and scans at least two removable test volumes.
- Inventory persists in SQLite.
- Scan resumes after restart.
- Offline volume is not marked deleted/empty.
- Paths, file types, sizes, and basic timestamps are catalogued.
- Nikon NEF is recognized.
- ExifTool adapter integrated or documented stub exists.
- SHA-256 streamed and deterministic.
- Exact duplicates grouped without deletion.
- Dashboard shows volume status, counts, formats, bytes, and errors.
- CSV export works.
- Source files remain unchanged in end-to-end tests.

## 17. v1.0 release gates
- Migration copy/verify tested with interrupted copies.
- Collision handling tested.
- Catalog backup/restore tested.
- Exact duplicate groups validated.
- Visual candidate review tested.
- D300 NEF fixtures pass.
- No source mutation in end-to-end tests.
- Recovery documentation complete.

## 18. Post-v1.0 feature: timestamp correction and camera synchronisation

Timestamp correction is a planned post-v1.0 capability, specified in docs/TIMESTAMP_CORRECTION_SPEC.md. It does not change the v1.0 release scope or the existing rule that source media is never modified.

Confirmed decisions:
- Camera identity uses both serial number and make/model: serial is preferred; make/model is a user-confirmed fallback.
- Both virtual catalogue corrections and export to new copies are supported; in-place source editing is prohibited.
- Both manual offsets and offsets calculated from user-confirmed same-moment photo pairs are supported.

The feature preserves original capture timestamps, calculates corrected timestamps as derived values, supports individual and camera-scoped corrections, previews bulk effects, detects overlapping rules, retains audit history, and supports reversible rule changes. Timezone interpretation is separate from fixed camera-clock offsets and must never be guessed silently.

Implementation is split into Phases 8–11 in DEVELOPMENT_PLAN.md: identity/foundation, virtual corrections, anchor-based synchronisation, then export to new copies. Phase 12 lists subsequent archive-intelligence candidates. Detailed behaviour and acceptance criteria are in docs/TIMESTAMP_CORRECTION_SPEC.md.
