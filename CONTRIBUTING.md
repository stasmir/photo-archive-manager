# Contributing

## Branches
- `main`: protected baseline.
- `feat/<module>-<description>`
- `fix/<description>`
- `docs/<description>`

All changes enter main through pull requests. CI must pass.

## Commit examples
- `feat(scanner): persist resumable scan checkpoints`
- `fix(metadata): handle missing Nikon capture timestamp`
- `test(duplicates): cover exact hash grouping`

## Pull request checklist
- [ ] Scope matches assigned task.
- [ ] Tests cover new behavior and regression cases.
- [ ] Full test suite passes.
- [ ] Public interfaces and docs are updated.
- [ ] Database changes include Alembic migration.
- [ ] No source media is modified.
- [ ] No private media, metadata, paths, or secrets are committed.
- [ ] Dependency licenses and rationale are documented.
- [ ] Safety implications are described.

Use synthetic fixtures or a curated non-sensitive local sample set. Real D300 NEF samples may be used locally but must not be committed without privacy and redistribution review.
