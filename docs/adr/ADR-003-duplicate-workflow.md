# ADR-003: Duplicate workflow
Status: Accepted

Decision: exact byte-identical duplicate detection first; visual similarity second.
Rationale: SHA-256 is deterministic for byte identity; perceptual matching is probabilistic.
Consequences: exact and visual groups have distinct types/UI; similarity requires human review; RAW+JPEG is a separate relationship; no automatic keeper selection or deletion.
