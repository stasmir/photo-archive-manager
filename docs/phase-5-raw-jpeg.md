# Phase 5 — RAW/JPEG relationships and NEF previews

## RAW/JPEG candidate pairing

The application reports a RAW/JPEG relationship only when both files:
- are in the same directory on the same registered volume;
- have the same filename stem, case-insensitively; and
- have successfully extracted, identical embedded capture timestamps.

A filename match without matching capture metadata is not enough. Ambiguous one-to-many matches are omitted rather than guessed. Pairs are review-only relationships: they are not exact duplicates, are not merged, and neither file is selected as the keeper.

## Nikon NEF preview

The preview adapter uses rawpy/LibRaw to extract the thumbnail embedded in a Nikon NEF. JPEG thumbnails are returned directly; bitmap thumbnails are encoded to JPEG in memory. No preview file is written to the source volume.

### Nikon D300 validation

Manually validated on two original Nikon D300 NEF files (`ART_2955.NEF` and `ART_2956.NEF`) using rawpy/LibRaw on macOS. Both produced valid embedded JPEG previews at 4288 × 2848 pixels. The resulting preview payloads were 669,950 bytes and 1,053,059 bytes respectively. The source files were not modified. These personal camera files are not committed to the repository.

Corrupt files, missing embedded thumbnails, and unsupported thumbnail formats may fail for an individual file. The preview adapter surfaces that error to its caller; callers processing collections must catch and record per-file failures so later files can continue.

## Safety and limitations

- All pairing is based on catalogued metadata; run capture-metadata extraction first.
- Filesystem modification time is not used as capture time.
- No source files are renamed, moved, modified, or deleted.
- This phase does not infer pairs across different directories or volumes.
