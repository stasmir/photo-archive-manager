# Scanner reliability and incomplete inventories

A scan is marked completed only when filesystem traversal finishes without
reported errors. The scanner fails the job when:

- `os.walk` reports a directory traversal error (including permission or I/O errors);
- a supported media file cannot be inspected for its size and modification time;
- a resume checkpoint is supplied but cannot be found in the current traversal;
- the scan root becomes unavailable or its device changes during traversal.

This is intentionally conservative. An inaccessible directory must not silently
produce a successful but incomplete inventory. Existing catalog rows are retained;
a failed scan does not infer that any previously catalogued file was deleted.

Symbolic links and the application catalogue directory remain intentionally
excluded. These exclusions are not scan errors.

The scanner remains read-only. It does not open media contents, hash, rename,
move, delete, repair, or write to source volumes. A file can still change after
its metadata was observed; downstream hashing and verification must continue to
check the recorded size and modification time before relying on an observation.

A resume checkpoint is a best-effort traversal marker, not a filesystem snapshot.
If the marker no longer exists, the scan fails rather than silently completing
with no candidates. If the marker exists, scanning resumes after it in the
current deterministic traversal order.
