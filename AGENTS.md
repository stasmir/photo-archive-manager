# AI Coding Agent Instructions

The approved specification is authoritative. Before coding, read README.md, TECHNICAL_SPEC.md, ARCHITECTURE.md, API_CONTRACTS.md, and relevant ADRs.

## Rules
- Python 3.12+; type hints on public interfaces.
- Keep domain logic independent of Streamlit and infrastructure libraries.
- SQLAlchemy for persistence; Alembic for schema changes.
- Use pathlib and streaming I/O. Never load large media files fully into RAM for hashing/copying.
- Use subprocess argument arrays, never shell-concatenated commands.
- Scanner, metadata, hash, and similarity modules must not modify source files.
- Never infer deletion from an offline volume.
- Never automatically choose a keeper or delete duplicate candidates.
- Never merge RAW+JPEG pairs or treat them as exact duplicates.
- Similarity groups require human review.
- UI text is English in v1.
- Bind UI to 127.0.0.1 by default. No telemetry or cloud upload.
- Do not add dependencies without rationale, license review, and alternatives.
- Schema changes require migration, tests, and documentation.
- Public interface changes require updating API_CONTRACTS.md.

## Collaboration
- Work only in the assigned module.
- Use a feature branch and pull request; never work directly on main.
- Avoid overlapping edits with other agents.
- Add unit and integration tests for all new behavior.
- Do not commit photos, private EXIF, serial numbers, local disk paths, or secrets.

## Required task completion report
1. Files changed.
2. Public interfaces added/changed.
3. Tests added and commands run.
4. Known limitations.
5. Data-safety implications.
6. Whether an ADR or database migration is needed.

## Prohibited shortcuts
- No broad silent exception handling.
- No silent fallback from capture date to filesystem modification time.
- No automatic duplicate deletion.
- No filename-only RAW/JPEG pairing.
- No cache or database writes into source folders.
