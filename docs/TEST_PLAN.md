# Test Plan

## Test layers
- Unit: date policy, path mapping, hash streaming, domain rules.
- Adapter: ExifTool, preview decoder, filesystem.
- Integration: SQLite, resumable scans, duplicate grouping.
- End-to-end: scan → catalog → hash → review → copy → verify.
- Manual: removable volumes and Nikon D300 samples.

## Synthetic fixtures
- Same bytes under different names and paths.
- Same bytes on different volumes.
- Same filename with different bytes.
- Same size with different bytes.
- JPEG recompression, resize, rotation, crop.
- NEF/JPEG from one capture.
- Similar timestamps but distinct captures.
- Missing EXIF date.
- Corrupt image and unreadable file.
- Unicode paths and spaces.
- Large file for streaming-memory test.
- Destination collision, full disk, and permission error.

## Nikon D300 validation
Use local-only samples from actual camera settings:
- NEF for each mode used by the owner.
- NEF with embedded preview.
- NEF + in-camera JPEG pair where available.
- NEF containing MakerNotes/lens/exposure fields.
- Deliberately truncated test copy.

Check extension detection, ExifTool metadata, capture date, dimensions, orientation, camera make/model, preview source, graceful decoder fallback, and unchanged source hash.

Do not commit personal photos or sensitive EXIF without explicit review.

## Safety tests
- Scanner never opens source files for writing.
- No directories/caches created under source roots.
- Offline volume does not mark records missing.
- Only completed scan can confirm missing paths under scanned root.
- Duplicate modules never delete.
- Similarity module never deletes.
- Migration never overwrites existing destination.
- Interrupted copy is detected and retryable.
- Verification mismatch blocks approval.
- Approval never removes source.
- Catalog backup restores successfully.

## Performance tests
Measure on target Mac: scan throughput, hashing throughput on HDD/SSD, metadata and preview throughput, peak RAM, SQLite growth, UI responsiveness. Record hardware, filesystem, and sample profile. Do not claim fixed throughput before measurement.

## Release blockers
Any source mutation, silent data loss, incorrect exact grouping, offline-volume misclassification, overwrite, false verification success, or unrecoverable catalog/job state.
