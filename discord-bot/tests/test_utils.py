"""Tests for the pure helpers in utils.py."""

from datetime import datetime, timedelta, timezone

import pytest

from utils import effective_days, format_time, now_utc, parse_iso_utc


# --- format_time ---------------------------------------------------------
@pytest.mark.parametrize(
    "days,expected",
    [
        (0, "0m"),
        (1 / 24, "1h 0m"),
        (2.5, "2d 12h"),
        (-1.0, "0m"),  # negatives clamp to zero
    ],
)
def test_format_time(days, expected):
    assert format_time(days) == expected


# --- parse_iso_utc -------------------------------------------------------
def test_parse_iso_utc_naive_becomes_utc():
    naive = datetime(2026, 1, 1, 12, 0, 0)
    parsed = parse_iso_utc(naive.isoformat())
    assert parsed is not None
    assert parsed.tzinfo == timezone.utc


def test_parse_iso_utc_aware_kept_as_utc():
    aware = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    parsed = parse_iso_utc(aware.isoformat())
    assert parsed == aware


def test_parse_iso_utc_bad_input_returns_none():
    assert parse_iso_utc("") is None
    assert parse_iso_utc("garbage") is None
    assert parse_iso_utc(None) is None  # type: ignore[arg-type]


# --- effective_days (bug fix #6) ----------------------------------------
def test_effective_days_naive_timestamp():
    ts = (now_utc() - timedelta(days=2)).replace(tzinfo=None).isoformat()
    r = effective_days(5.0, ts)
    assert 2.9 < r < 3.1


def test_effective_days_aware_timestamp():
    ts = (now_utc() - timedelta(days=2)).isoformat()
    r = effective_days(5.0, ts)
    assert 2.9 < r < 3.1


def test_effective_days_clamps_to_zero():
    ts = (now_utc() - timedelta(days=5)).isoformat()
    assert effective_days(1.0, ts) == 0.0


def test_effective_days_no_timestamp():
    assert effective_days(4.0, None) == 4.0
    assert effective_days(-1.0, None) == 0.0


def test_effective_days_bad_timestamp_returns_stored():
    assert effective_days(4.0, "not-a-date") == 4.0
