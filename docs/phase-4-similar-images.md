# Phase 4 — Visually similar image candidates

## Behaviour

- Calculates a 64-bit perceptual hash (pHash) for JPEG, PNG, TIFF, BMP and WebP images.
- Compares hashes using Hamming distance; lower distances indicate more similar image structure.
- Default review threshold is 6 bits and can be adjusted in the application API.
- Results are file pairs for manual inspection, not a decision that images are duplicates.

## Safety and scope

- Source images are opened for reading only. No source file is renamed, moved, edited or deleted.
- Files are checked against the last inventory size and modification time before processing.
- Symbolic links are rejected by the similarity hashing service.
- NEF and other RAW formats are intentionally skipped in this phase. RAW preview decoding will be added only after validating the Nikon D300 path with real sample files.
- Exact duplicate detection remains a separate SHA-256 feature. RAW/JPEG pairing is not implemented here.

## Performance

Candidate generation uses multi-index hashing. Each 64-bit pHash is split into max_distance + 1 disjoint bit chunks and indexed by chunk value. By the pigeonhole principle, any pair within the configured Hamming threshold must share at least one complete chunk, so the index does not discard valid matches. Candidate pairs are then checked with the exact 64-bit Hamming distance.

This avoids the unconditional all-pairs comparison for typical thresholds and broadly distributed hashes. Dense clusters (for example, many identical hashes) can still produce quadratic candidate counts; that is unavoidable when the requested result itself contains a large number of matching pairs. Threshold 64 intentionally compares all pairs. The implementation remains read-only and requires no database migration.
