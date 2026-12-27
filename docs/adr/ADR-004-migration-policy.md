# ADR-004: Migration policy
Status: Accepted

Decision: copy → verify → manual approval.
Consequences: migration copies rather than moves; destination is SHA-256 verified; collisions never overwrite; approval accepts the copy only; source deletion is not implemented in v1.
