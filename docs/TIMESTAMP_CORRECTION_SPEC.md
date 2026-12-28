# Timestamp Correction and Camera Synchronisation

Status: proposed feature specification, decisions confirmed by product owner
Target: post-v1.0

## 1. Goals

Correct inaccurate camera clocks across a photo collection without losing original evidence. Support individual-photo correction, fixed offsets for a selected camera, offsets calculated from user-confirmed same-moment photo pairs, virtual catalogue corrections, and export of corrected metadata to new copies.

The feature must not modify source files. A corrected timestamp is derived data until the user explicitly exports a copy.

## 2. Confirmed product decisions

| Decision | Required behaviour |
|---|---|
| Camera identity | Use both serial number and make/model. Prefer a stable body serial number when present; use make/model as a fallback. |
| Correction outputs | Support virtual catalogue corrections and export of corrected metadata to new files. Never overwrite source files. |
| Synchronisation | Support manual offset entry and offset calculation from user-confirmed same-moment photo pairs. |

Camera model alone is not a unique identity: two bodies of the same model may have different clock errors. If serial metadata is absent, ambiguous, duplicated, or inconsistent, disclose that limitation and require confirmation before applying a broad rule.

## 3. Timestamp concepts

Keep these values distinct:
1. Original capture timestamp — parsed from source metadata, preserved exactly as a source value where practical.
2. Corrected capture timestamp — derived value used for browsing, timeline, sorting, event grouping, and date-based archive planning when a correction is active.
3. Filesystem timestamps — mtime/ctime observations, displayed separately and never substituted for capture time.
4. Correction offset — signed duration applied to the original capture timestamp.
5. Timezone interpretation — timezone/offset information only when explicitly present or user-supplied; never infer it silently.

Display original and corrected values side by side. A correction must not rewrite or erase original EXIF values in the catalogue.

## 4. Correction modes

### 4.1 Individual photo correction
The user can select one photo and enter an exact corrected date/time or a signed offset (hours, minutes, seconds). Show original value, proposed value, and date-boundary changes before applying.

### 4.2 Camera-wide or scoped offset rule
Apply a signed offset to all photos belonging to a selected camera identity. Optionally restrict by capture date/time range, selected volume(s), selected folder/root, or explicit media files. Default scope is the selected camera identity, not every file from the same model. Show affected-file count and sample before applying. Support preview, apply, disable, edit, and undo/revert. Rule application must be deterministic and idempotent; rescans must never add the same offset repeatedly.

### 4.3 Synchronise from same-moment reference photos
The user selects a reference photo from a correctly timed camera and a corresponding photo from the camera with the wrong clock, and explicitly confirms they represent the same moment. Calculate:

    offset = reference_camera_timestamp - target_camera_timestamp

Allow multiple anchor pairs. Report each calculated offset, spread/consistency, and outliers. Do not apply automatically when anchors disagree beyond a configurable tolerance. The user must approve the proposed rule and its scope.

Filename equality, folder proximity, visual similarity, or timestamp proximity alone must never be treated as proof that two photos show the same moment. Candidate suggestions may assist selection, but user confirmation is required.

### 4.4 Combining modes and precedence
Support both manual and anchor-derived offsets. The user may inspect an anchor-derived result and save it as a camera rule or edit it manually. Avoid stacking overlapping rules silently. If a file matches multiple active rules, flag the conflict and require resolution. Individual-photo overrides take precedence over a camera rule only when the UI explicitly shows this precedence.

## 5. Camera identity and metadata

Extract, where available: camera make, camera model, body serial number/serial number, source metadata tag, and extraction status.

Use serial number as the preferred identity key, namespaced by make/model where useful. If serial is missing, use a user-confirmed make/model identity and clearly warn that multiple physical bodies may be conflated. Not every format or camera exposes a serial number. Serial numbers are private metadata: exclude them from logs, exports, screenshots, and fixtures by default.

## 6. Persistence model (logical)

Add an additive, migration-managed schema.

### camera_identities
- id
- make
- model
- serial_number (nullable; protected from routine logs/exports)
- identity_key
- identity_method (serial / make_model_fallback / user_confirmed)
- display_name
- created_at, updated_at

### timestamp_correction_rules
- id
- name
- camera_identity_id (nullable for explicit file-only rules)
- offset_seconds (signed integer)
- scope_json (date range, volume IDs, folder prefixes, or explicit file IDs)
- method (manual / anchor_sync)
- status (draft / active / disabled / superseded)
- created_at, updated_at, applied_at
- notes

### timestamp_sync_anchors
- id
- rule_id
- reference_media_file_id
- target_media_file_id
- calculated_offset_seconds
- user_confirmed
- created_at

### media_timestamp_overrides
- id
- media_file_id
- original_timestamp_snapshot
- corrected_timestamp
- offset_seconds
- rule_id (nullable)
- reason
- created_at, updated_at
- active

Store the original parsed timestamp in existing metadata records; do not replace it with the corrected value. Prefer derived computation from original timestamp plus active rule, with explicit per-file overrides stored separately. Preserve audit history when a rule is changed or disabled.

## 7. UI requirements

Add a Timestamp Correction area with camera inventory and identity status; per-camera photo counts/date ranges; per-photo original/corrected timestamp view; manual offset editor; same-moment anchor-pair workflow; proposed offset and consistency report; scope preview with affected count/sample rows; overlapping-rule warnings; correction history and revert controls; CSV report of original/corrected timestamps and applied rule. Serial numbers are excluded from CSV by default.

Timeline, browser, filters, and migration planning should use corrected capture time when active, while allowing inspection/filtering by original capture time.

## 8. Export corrected metadata

Export creates new copies in a user-selected destination. It must:
- provide a dry-run listing source, destination, metadata fields to change, and collision checks;
- never overwrite an existing destination;
- preserve image content where technically possible and verify content hashes or document format-specific limitations;
- preserve unrelated metadata and MakerNotes where the selected tool/format supports it;
- write corrected capture time to appropriate metadata tags, including related date tags only under an explicit documented policy;
- reopen metadata and verify the requested corrected value;
- record source/output paths, hashes, tool/version, tags changed, and verification result;
- never write to source roots.

Some formats or RAW containers may not support safe metadata rewriting while preserving all proprietary metadata. In those cases, retain the virtual correction and report export as unsupported rather than risking the original.

## 9. Safety, correctness, and edge cases

- Original files are read-only; no in-place metadata editing.
- Preserve subsecond precision where available.
- Handle shifts across midnight, month/year boundaries, leap days, and daylight-saving transitions.
- Do not silently reinterpret naive EXIF wall-clock timestamps as UTC.
- Keep timezone correction distinct from fixed camera-clock offset. If timezone/DST interpretation is unknown, ask the user or preserve a naive local timestamp.
- Rescans must not reset corrections or multiply offsets.
- Changed source files must be detected through existing file identity/hash invalidation; stale metadata must be re-extracted before correction is recomputed.
- Offline volumes remain offline; correction records remain attached to stable media/volume identities.
- Bulk operations require preview and explicit confirmation.
- Provide undo by disabling/reverting a rule, not by rewriting source metadata.
- Record operation history without exposing serial numbers or sensitive EXIF in routine logs.

## 10. Acceptance criteria

1. Extract camera make/model and serial where available; missing serials are handled safely.
2. Two same-model camera bodies can be distinguished when serial numbers are present.
3. A user can correct one photo by exact value or signed offset.
4. A user can preview and apply a signed offset to a selected camera and optional scope.
5. A user can create anchor pairs from two cameras and calculate a proposed offset.
6. Inconsistent anchors are flagged and cannot be silently auto-applied.
7. Repeated scans do not stack or duplicate corrections.
8. Original timestamps remain accessible and unchanged.
9. Browser/timeline use corrected timestamps consistently and show correction provenance.
10. Conflicting rules are detected and require explicit resolution.
11. Revert/disable restores the original derived view without modifying source files.
12. Export creates verified new copies or reports a safe unsupported result; source hashes remain unchanged.
13. Tests cover timezone ambiguity, DST, subsecond precision, date boundaries, stale metadata, missing/duplicate serials, and interrupted export.

## 11. Suggested implementation phases

See DEVELOPMENT_PLAN.md. Implement schema and pure domain logic before UI or metadata export.
