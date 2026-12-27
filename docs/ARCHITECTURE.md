# Architecture

## 1. Style
Use a modular monolith with clean boundaries. Do not introduce microservices. Domain and application logic must not depend on Streamlit, SQLAlchemy, ExifTool, LibRaw, or filesystem implementations.

## 2. Layers
1. Presentation: Streamlit pages and UI state.
2. Application: scan, catalog, duplicate, pairing, migration, backup use cases.
3. Domain: entities, value objects, date policy, duplicate semantics.
4. Infrastructure: SQLite/SQLAlchemy, filesystem, ExifTool, RawPy/LibRaw, hashing, previews, logging.

Dependencies point inward. Only `ui` imports Streamlit.

## 3. Suggested package structure
```text
src/photo_archive/
  app.py
  config/
  domain/entities/
  domain/value_objects/
  domain/policies/
  application/scan/
  application/catalog/
  application/duplicates/
  application/pairing/
  application/migration/
  application/backup/
  ports/
  infrastructure/filesystem/
  infrastructure/database/
  infrastructure/metadata/
  infrastructure/raw/
  infrastructure/hashing/
  infrastructure/preview/
  infrastructure/video/
  ui/pages/
  ui/components/
```

## 4. Components
- Volume registry: stable volume identity; mount path is mutable observation.
- Scanner: read-only traversal, media identification, stat capture, checkpointing.
- Metadata adapters: ExifTool primary source; normalize fields into application-owned types.
- RAW adapter: embedded preview first, LibRaw/RawPy fallback.
- Hash service: streaming SHA-256.
- Similarity service: normalized preview + perceptual hashes.
- Catalog: volumes, media, jobs, hashes, relationships, operations.
- Migration: dry-run, copy, verify, report, manual approval; no source deletion.
- UI: calls application services only.

## 5. Data flows
Inventory: volume registration → scan job → traversal → media identification → metadata → catalog upsert → checkpoint.

Exact duplicates: candidate records → optional size prefilter → SHA-256 → exact groups → review UI.

Visual similarity: image → preview adapter → normalized derivative → pHash/dHash → candidate group → human review.

Migration: selection → dry-run → destination validation → copy → destination hash → compare → record → manual approval.

## 6. Concurrency
Start with bounded thread pools for I/O-bound work. Avoid unbounded queues and too many simultaneous reads from spinning HDDs. Configure limits separately for traversal, metadata, hashing, and preview generation. Persist job status and checkpoints.

## 7. Cache
Previews and intermediate signatures are derived artifacts. Store them in an app-managed cache, never source folders. Cache keys include volume identity and source version signals (relative path, size, mtime; content hash when available). Cache is rebuildable.

## 8. Error categories
Volume offline, permission denied, file vanished, unsupported format, corrupt media, metadata failure, preview failure, hash failure, destination full, copy interrupted, verification mismatch, database error. Per-file errors must not abort an entire volume scan.

## 9. Runtime
Bind Streamlit to 127.0.0.1. No remote mode in v1. Any remote mode requires a security ADR.

## 10. Observability
Structured logs include job/operation IDs, volume ID, media record ID, stage, duration, and error category. Avoid logging sensitive EXIF values by default.

### Phase 2 metadata implementation note

The initial metadata adapter uses ExifRead to read EXIF/TIFF tags from JPEG and TIFF-based RAW containers (including NEF metadata where the tag layout is supported). It stores capture-date observations in a separate `media_metadata` table. It does not decode RAW pixels, generate previews, or use filesystem timestamps as a substitute for capture time. Corrupt/unsupported files receive an explicit status; one file's metadata issue does not stop processing the remaining catalogued images.
