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

## Post-v1.0 roadmap — timestamp correction and archive intelligence

### Phase 8 — Camera identity and timestamp foundation
Extract and persist camera make/model/serial metadata; define camera identity resolution and user-confirmed fallback; add additive Alembic schema for camera identities and correction history; implement pure timestamp arithmetic and original-versus-corrected presentation contracts.
Exit: real D300 samples and synthetic fixtures demonstrate stable camera identity where serials exist; missing/ambiguous serials are surfaced; existing catalogues migrate without data loss; source files remain unchanged.

### Phase 9 — Virtual timestamp corrections
Implement individual overrides and manual camera-scoped signed-offset rules, optional date/volume/folder scope, preview of affected files, rule conflict detection, idempotent recalculation, audit history, disable/revert, and CSV reporting.
Exit: corrections survive rescans/restarts, do not stack, and browser/timeline/migration planning consistently use corrected time while retaining original time for inspection.

### Phase 10 — Anchor-based camera synchronisation
Build the same-moment reference-pair workflow; calculate signed offsets; support multiple anchors; report spread/outliers and require approval; save approved offsets as camera rules.
Exit: known-offset fixtures recover expected offsets; inconsistent anchors block silent application; user confirmation is required for every anchor.

### Phase 11 — Corrected-metadata export
Add dry-run export to new copies only; format-specific metadata write adapters; collision-safe output; preserve unrelated metadata where supported; reopen and verify changed tags; operation journal and recovery.
Exit: supported formats export verified copies, unsupported RAW/container cases fail safely, and source hashes are unchanged.

### Phase 12 — Archive intelligence and usability
After timestamp correction is stable: visual timeline/event grouping with manual event names; burst/near-duplicate review; advanced metadata filters and saved searches; archive health dashboard (volume inventory, offline state, backup verification, missing-file evidence, capacity); optional GPS/map browsing with explicit privacy controls.
Exit: each feature has independent acceptance tests and no automated destructive actions.

Implementation order is intentionally conservative: virtual corrections first, export last. Do not combine timestamp export with the first virtual-correction PR.
