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

The similarity search now uses a BK-tree keyed by exact Hamming distance. Each image queries the index for hashes within the configured radius, then is inserted; identical hashes are stored together at one tree node. The final distance is still calculated exactly, so results remain exhaustive within the requested radius. BK-tree performance depends on hash distribution and can degrade in the worst case, so benchmark representative collections before scaling to very large archives.
