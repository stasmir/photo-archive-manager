from datetime import datetime, timedelta

import pytest

from photo_archive.application.timestamp_correction.synchronisation import (
    DEFAULT_ANCHOR_TOLERANCE_SECONDS,
    TimestampSyncAnchor,
    analyse_timestamp_sync_anchors,
    calculate_anchor_offset,
    require_consistent_timestamp_sync,
)


def _anchor(offset_seconds: int, *, confirmed: bool = True) -> TimestampSyncAnchor:
    target = datetime(2025, 5, 1, 12, 0, 0)
    reference = target + timedelta(seconds=offset_seconds)
    return TimestampSyncAnchor(
        reference_timestamp=reference.isoformat(),
        target_timestamp=target.isoformat(),
        user_confirmed=confirmed,
    )


def test_calculate_anchor_offset_uses_reference_minus_target() -> None:
    assert calculate_anchor_offset(
        "2025-05-01T12:00:07", "2025-05-01T12:00:00"
    ) == 7


def test_calculate_anchor_offset_handles_negative_offsets() -> None:
    assert calculate_anchor_offset(
        "2025-05-01T11:59:53", "2025-05-01T12:00:00"
    ) == -7


def test_anchor_analysis_accepts_offsets_within_default_tolerance() -> None:
    result = analyse_timestamp_sync_anchors(
        [_anchor(3600), _anchor(3601), _anchor(3599)]
    )

    assert result.consistent
    assert result.proposed_offset_seconds == 3600
    assert result.spread_seconds == 2
    assert result.outlier_indices == ()
    assert result.tolerance_seconds == DEFAULT_ANCHOR_TOLERANCE_SECONDS
    assert require_consistent_timestamp_sync(result) == 3600


def test_anchor_analysis_flags_outlier_and_blocks_application() -> None:
    result = analyse_timestamp_sync_anchors(
        [_anchor(3600), _anchor(3601), _anchor(3610)]
    )

    assert not result.consistent
    assert result.outlier_indices == (2,)
    with pytest.raises(ValueError, match="disagree"):
        require_consistent_timestamp_sync(result)


def test_anchor_analysis_requires_explicit_user_confirmation() -> None:
    with pytest.raises(ValueError, match="explicitly confirmed"):
        analyse_timestamp_sync_anchors([_anchor(3600, confirmed=False)])


def test_anchor_analysis_rejects_empty_pairs_and_negative_tolerance() -> None:
    with pytest.raises(ValueError, match="At least one"):
        analyse_timestamp_sync_anchors([])
    with pytest.raises(ValueError, match="cannot be negative"):
        analyse_timestamp_sync_anchors([_anchor(0)], tolerance_seconds=-1)


def test_anchor_analysis_rejects_mixed_timezone_awareness() -> None:
    anchor = TimestampSyncAnchor(
        reference_timestamp="2025-05-01T12:00:00+01:00",
        target_timestamp="2025-05-01T11:00:00",
        user_confirmed=True,
    )
    with pytest.raises(ValueError, match="timezone"):
        analyse_timestamp_sync_anchors([anchor])
