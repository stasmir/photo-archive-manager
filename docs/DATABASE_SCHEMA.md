# Database Schema — Logical Model

Implement with SQLAlchemy and Alembic. This is the logical model; exact columns may be refined without changing semantics.

## Entities

### volumes
`id`, `volume_uuid` (nullable/indexed), `volume_name`, `filesystem`, `capacity_bytes`, `mount_path_last_seen`, `status` (online/offline/unknown), `first_seen_at`, `last_seen_at`.

### scan_roots
`id`, `volume_id`, `relative_root`, `enabled`, `last_completed_scan_at`.

### scan_jobs
`id`, `volume_id`, `root_id`, `status` (queued/running/paused/completed/failed/cancelled), `files_seen`, `files_processed`, `last_checkpoint`, `started_at`, `updated_at`, `completed_at`, `error_summary`.

### media_files
`id`, `volume_id`, `relative_path`, `filename`, `extension`, `media_kind`, `format_family`, `size_bytes`, `mtime_ns`, `capture_datetime_original`, `capture_timezone_offset`, `camera_make`, `camera_model`, `width`, `height`, `orientation`, `metadata_status`, `hash_status`, `file_status`, `first_seen_at`, `last_scanned_at`.

Unique constraint: `(volume_id, relative_path)`.

### file_hashes
`id`, `media_file_id` (unique FK), `algorithm` (sha256), `digest`, `calculated_at`, `file_size_at_hash`, `file_mtime_ns_at_hash`, `status`.

### image_signatures
`media_file_id` (PK/FK), `phash`, `dhash`, `preview_cache_key`, `algorithm_version`, `generated_at`, `status`.

### media_relationships
`id`, `source_media_id`, `target_media_id`, `relationship_type` (raw_jpeg_candidate/same_capture_candidate/edited_variant_candidate), `confidence`, `evidence_json`, `reviewed_status` (pending/accepted/rejected), `created_at`, `reviewed_at`.

### duplicate_groups
`id`, `group_type` (exact/visual_candidate), `algorithm`, `algorithm_version`, `created_at`, `review_status`.

### duplicate_group_members
`duplicate_group_id`, `media_file_id`, `score`, `evidence_json`; composite primary key.

### migration_jobs
`id`, `destination_volume_id`, `destination_root`, `status`, `created_at`, `completed_at`, `approved_at`.

### migration_items
`id`, `migration_job_id`, `source_media_file_id`, `destination_relative_path`, `status` (planned/copying/copied/verified/failed/approved), `source_sha256`, `destination_sha256`, `bytes_copied`, `error`.

### operation_log
`id`, `operation_id`, `operation_type`, `entity_type`, `entity_id`, `status`, `started_at`, `finished_at`, `details_json`.

## Persistence rules
- Store paths relative to registered volume root.
- Store volume identity separately from mount path.
- Offline does not mean missing.
- Use UTC for application event timestamps; preserve capture offset separately.
- Use transactions and WAL where appropriate.
- Index volume/path, capture date, extension, size, SHA-256, camera model, and job status.
- Schema changes require Alembic migrations.
- Never store original image binaries in SQLite.
- Catalog path: `PHOTO_ARCHIVE/.photo-archive-manager/catalog.sqlite3`.
- Exclude `.photo-archive-manager` from media scanning.
- Use SQLite backup API or equivalent transaction-safe method; never naively copy a live DB file.

## Phase 2 additive table

### media_metadata
`media_file_id` (PK/FK to media_files), `status`, `capture_datetime`, `source_tag`, `error`, `extracted_at`.

This is an additive table created by SQLAlchemy metadata initialisation. Existing `media_files` rows and existing catalog data are not rewritten. Capture timestamps are stored as the parsed EXIF wall-clock value; the original source tag name is retained. Timezone offsets and camera/lens/dimension fields remain future work. For formal production migrations, this table must be represented in Alembic before schema evolution beyond this additive bootstrap.
