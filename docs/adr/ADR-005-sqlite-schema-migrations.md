# ADR-005: Manage SQLite schema evolution with Alembic

- Status: Accepted
- Date: 2026-12-31

## Context

The catalog is a user-data SQLite database stored alongside the archive. Historically,
`InventoryCatalog` created missing tables with SQLAlchemy `create_all()`. This does
not record schema versions and cannot safely distinguish a fresh database from an
existing catalog with an incompatible or incomplete schema.

## Decision

- Use Alembic for schema version tracking and future schema changes.
- A fresh database is initialized through the initial Alembic revision.
- A pre-Alembic database is adopted only when its table and column names match the
  current supported legacy schema. Adoption stamps the initial revision; it does not
  recreate tables or rewrite records.
- Unknown or partial schemas fail closed with an error. The application must not
  attempt a destructive repair or silently create missing tables.
- The initial baseline is intentionally irreversible. Future revisions must use
  explicit, immutable Alembic operations and must provide upgrade tests.
- The catalog is never deleted or recreated automatically.

## Safety and limitations

The legacy adoption check currently validates table and column names, not every
constraint, index, or SQL type. It is intended only to recognize the exact legacy
schema shape produced by the application's prior SQLAlchemy metadata. A mismatch
must be investigated and backed up before any manual intervention. This bootstrap
does not alter photo files or their metadata.
