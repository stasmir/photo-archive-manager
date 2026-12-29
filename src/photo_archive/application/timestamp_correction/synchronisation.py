"""Anchor-based camera clock synchronisation from user-confirmed photo pairs.

This module performs pure calculations only. It never infers that two photos
show the same moment and never changes catalogue or source-file timestamps.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from statistics import median


DEFAULT_ANCHOR_TOLERANCE_SECONDS = 2


@dataclass(frozen=True, slots=True)
class TimestampSyncAnchor:
    """A user-confirmed pair of timestamps depicting the same real-world moment."""

    reference_timestamp: str
    target_timestamp: str
    user_confirmed: bool = False


@dataclass(frozen=True, slots=True)
class TimestampSyncResult:
    """Calculated offset and consistency diagnostics for a set of anchors."""

    offsets_seconds: tuple[float, ...]
    proposed_offset_seconds: int
    spread_seconds: float
    outlier_indices: tuple[int, ...]
    tolerance_seconds: float
    consistent: bool
    requires_confirmation: bool = True


def _parse_timestamp(value: str) -> datetime:
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid ISO 8601 timestamp: {value!r}") from exc


def calculate_anchor_offset(
    reference_timestamp: str, target_timestamp: str
) -> float:
    """Return reference-camera time minus target-camera time in seconds."""
    reference = _parse_timestamp(reference_timestamp)
    target = _parse_timestamp(target_timestamp)
    if (reference.utcoffset() is None) != (target.utcoffset() is None):
        raise ValueError("Both anchor timestamps must either include a timezone or omit it.")
    return (reference - target).total_seconds()


def analyse_timestamp_sync_anchors(
    anchors: tuple[TimestampSyncAnchor, ...] | list[TimestampSyncAnchor],
    *,
    tolerance_seconds: float = DEFAULT_ANCHOR_TOLERANCE_SECONDS,
) -> TimestampSyncResult:
    """Analyse explicitly confirmed anchor pairs; never silently accept unconfirmed pairs."""
    if tolerance_seconds < 0:
        raise ValueError("Anchor tolerance cannot be negative.")
    if not anchors:
        raise ValueError("At least one same-moment anchor pair is required.")
    if any(not anchor.user_confirmed for anchor in anchors):
        raise ValueError("Every anchor pair must be explicitly confirmed by the user.")

    offsets = tuple(
        calculate_anchor_offset(anchor.reference_timestamp, anchor.target_timestamp)
        for anchor in anchors
    )
    centre = median(offsets)
    outliers = tuple(
        index
        for index, offset in enumerate(offsets)
        if abs(offset - centre) > tolerance_seconds
    )
    spread = max(offsets) - min(offsets)
    # Use the median so one inconsistent pair cannot pull the proposed value.
    proposed = int(round(centre))
    consistent = not outliers and spread <= tolerance_seconds

    return TimestampSyncResult(
        offsets_seconds=offsets,
        proposed_offset_seconds=proposed,
        spread_seconds=spread,
        outlier_indices=outliers,
        tolerance_seconds=float(tolerance_seconds),
        consistent=consistent,
    )


def require_consistent_timestamp_sync(result: TimestampSyncResult) -> int:
    """Return the proposed offset only when anchors agree within the chosen tolerance."""
    if not result.consistent:
        raise ValueError(
            "Anchor offsets disagree beyond the configured tolerance; "
            "review the pairs or increase the tolerance explicitly."
        )
    return result.proposed_offset_seconds
