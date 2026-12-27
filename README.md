# Photo Archive Manager

Local-first macOS application for cataloguing, deduplicating, browsing, and safely migrating photo/video archives.

## Approved baseline
- Platform: macOS Apple Silicon; initial target MacBook Pro M1 Max, 32 GB RAM.
- Camera validation: Nikon D300 NEF.
- Collection: approximately 2–5 TB across 10+ removable disks.
- UI: English, local web application.
- Catalog: SQLite on the primary archive disk, adjacent to the archive (or an explicitly selected application-data location during initial inventory).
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

## Run the local dashboard

Python 3.12+ is required. From the repository root:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
streamlit run src/photo_archive/ui/app.py --server.address 127.0.0.1
```

Open the local URL printed by Streamlit. The app does not expose itself to the LAN. Enter a mounted disk path and a stable volume identifier, then explicitly start a scan. The default catalog is stored under `~/Library/Application Support/Photo Archive Manager/`; it can be changed in the sidebar. For the final archive setup, place the catalog on the primary archive disk and keep an independent backup.

The dashboard provides volume summaries, file filtering, scan status, and a UTF-8 CSV inventory export. Disconnected disks are not scanned and are never interpreted as empty.

## Contributor entry point
Read `AGENTS.md`, `CONTRIBUTING.md`, and all documents under `docs/` before coding.

This package is an incrementally implemented application; features not listed above may still be planned rather than implemented.
