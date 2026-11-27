from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd
import pytest

from harness.cutoff import (
    assert_cutoff_ready,
    assert_rows_within_cutoff,
    latest_usable_cutoff,
    parse_cutoff,
)

C = "2026-12-01T06:00:00+09:00"


def _utc(text: str) -> datetime:
    return datetime.fromisoformat(text).astimezone(UTC)


@pytest.mark.parametrize("value", [C, "2026-11-30T21:00:00+00:00", "2026-11-30T21:00:00Z"])
def test_parse_cutoff_accepts_0600_kst_in_any_offset(value):
    assert parse_cutoff(value).isoformat() == C


@pytest.mark.parametrize(
    "value, message",
    [
        ("", "MMR_CUTOFF is required"),
        ("2026-12-01T06:00:00", "must include a UTC offset"),
        ("2026-12-01T06:00:00+00:00", "exactly 06:00 KST"),
        ("2026-12-01T06:00:01+09:00", "exactly 06:00 KST"),
        ("2026-12-01T08:00:00+09:00", "exactly 06:00 KST"),
        ("not-a-date", "not an ISO-8601"),
    ],
)
def test_parse_cutoff_rejects_invalid_values(value, message):
    with pytest.raises(ValueError, match=message):
        parse_cutoff(value)


def test_cutoff_must_wait_for_delete_deadline():
    cutoff = parse_cutoff(C)

    with pytest.raises(ValueError, match="can still be deleted"):
        assert_cutoff_ready(cutoff, now=_utc("2026-12-01T09:59:59+09:00"))
    assert "WARNING" in assert_cutoff_ready(cutoff, now=_utc("2026-12-01T10:00:00+09:00"))
    assert assert_cutoff_ready(cutoff, now=_utc("2026-12-01T10:10:00+09:00")) is None


def test_latest_usable_cutoff_is_today_only_after_1010_kst():
    assert latest_usable_cutoff(_utc("2026-12-01T10:09:59+09:00")).isoformat() == (
        "2026-11-30T06:00:00+09:00"
    )
    assert latest_usable_cutoff(_utc("2026-12-01T10:10:00+09:00")).isoformat() == C


def test_rows_within_cutoff_treat_naive_played_at_as_utc():
    cutoff = parse_cutoff(C)
    at_cutoff = pd.Series([pd.Timestamp("2026-11-30 21:00:00")])  # UTC 벽시계 = 06:00 KST
    past = pd.Series([pd.Timestamp("2026-11-30 21:00:01")])

    assert assert_rows_within_cutoff(at_cutoff, cutoff).isoformat() == "2026-11-30T21:00:00+00:00"
    with pytest.raises(RuntimeError, match="go past MMR_CUTOFF"):
        assert_rows_within_cutoff(past, cutoff)


def test_rows_within_cutoff_accepts_tz_aware_played_at():
    cutoff = parse_cutoff(C)
    aware = pd.Series(pd.to_datetime(["2026-12-01T05:59:59+09:00"], utc=True))

    assert assert_rows_within_cutoff(aware, cutoff) < pd.Timestamp(cutoff)
