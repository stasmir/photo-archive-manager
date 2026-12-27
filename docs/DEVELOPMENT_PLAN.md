# Development Plan

## Phase 0 — Repository foundation
Create private GitHub repo, add docs, pyproject, CI, lint/type/test configuration, app entry point, and ADR process.
Exit: clean install, CI passes, placeholder UI launches.

## Phase 1 — Inventory Scanner (v0.1 / P0)
Volume registration; read-only traversal; media extension registry; SQLAlchemy models and Alembic initial migration; resumable jobs/checkpoints; CSV export; dashboard.
Exit: scan multiple removable test volumes, restart/resume, no source mutations.

## Phase 2 — Metadata and Nikon NEF (v0.2)
ExifTool adapter; normalized metadata; capture date policy; D300 NEF fixtures; embedded preview; RawPy/LibRaw fallback where supported.
Exit: real D300 samples tested and capability/error report produced.

## Phase 3 — Exact duplicates (v0.3)
Streaming SHA-256; hash invalidation; exact groups; review UI and CSV.
Exit: identical bytes with different names group; near-identical files do not.

## Phase 4 — Similar images and pairing (v0.4–v0.5)
Preview cache; pHash/dHash; review UI; RAW+JPEG evidence; browser and timeline.
Exit: candidates clearly distinguished from exact duplicates.

## Phase 5 — Migration (v0.6–v0.7)
Dry-run; capacity/path validation; collision-safe planner; streaming copy; hash verification; resumable copy; manual approval.
Exit: interrupted copy safely retried; mismatches block approval; originals unchanged.

## Phase 6 — Backup and integrity (v0.8)
Transaction-safe catalog backup; independent media verification; integrity report; recovery docs.
Exit: restore catalog backup and verify archive/backup samples.

## Phase 7 — Stabilization (v1.0)
Benchmark on target Mac; long-run scan; error handling; UX; packaging; recovery drill.
Exit: all release gates in TECHNICAL_SPEC pass.

## Parallel workstreams
After Phase 0 contracts merge:
- A: scanner + volume registry
- B: metadata + Nikon NEF adapter
- C: UI shell/dashboard using mocked application services
- D: hash + duplicate engine
- E: migration/backup after catalog contracts stabilize

One maintainer owns database schema integration. Do not let multiple agents independently redesign schema.
