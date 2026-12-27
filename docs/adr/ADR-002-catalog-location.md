# ADR-002: SQLite catalog location
Status: Accepted

Decision: primary SQLite catalog resides on the primary archive disk, adjacent to media, at `PHOTO_ARCHIVE/.photo-archive-manager/catalog.sqlite3`.

Consequences:
- The hidden app directory is excluded from media scanning.
- A transaction-safe catalog backup must also exist on the Mac and/or independent backup disk.
- When the archive disk is offline, the app must not write to a stale local copy without a defined reconciliation policy.
- The database is not the only backup of archive state.
