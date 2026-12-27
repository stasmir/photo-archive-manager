# Implementation Notes and Open Questions

Resolve with evidence or an ADR; do not guess.

1. Confirm ExifTool installation/distribution on macOS and license obligations.
2. Validate RawPy/LibRaw against actual Nikon D300 NEF samples and Apple Silicon packaging.
3. Test volume identity discovery on APFS, HFS+, and exFAT removable disks.
4. Define read-only catalog behavior when primary archive disk is offline.
5. Do not add FastAPI until a concrete need exists.
6. Calibrate pHash thresholds using labeled data, including similar burst shots.
7. Define timezone policy for EXIF values without timezone.
8. Test case-sensitive and case-insensitive filesystems.
9. Define preview cache eviction and disk-space limits.
10. Document catalog restore before v1.0.

No open question may weaken non-destructive safety.
