"""Tests for the alert-state classification + channel resolution."""

import pytest

from cogs.alerts import AlertState, classify, resolve_alert_channel_id
from config import ALERT_CHANNELS


@pytest.mark.parametrize(
    "hours,expected",
    [
        (0.0, AlertState.CRITICAL),
        (2.0, AlertState.CRITICAL),
        (2.5, AlertState.VERY_LOW),
        (12.0, AlertState.VERY_LOW),
        (13.0, AlertState.LOW),
        (24.0, AlertState.LOW),
        (24.5, AlertState.HEALTHY),
        (1000.0, AlertState.HEALTHY),
    ],
)
def test_classify(hours, expected):
    assert classify(hours) == expected


def test_resolve_alert_channel_falls_back_to_global(monkeypatch):
    # Empty ALERT_CHANNELS should always yield the global fallback.
    monkeypatch.setattr("cogs.alerts.ALERT_CHANNELS", {})
    monkeypatch.setattr("cogs.alerts.ALERT_CHANNEL_ID", 999)
    assert resolve_alert_channel_id("2491", AlertState.CRITICAL) == 999


def test_resolve_alert_channel_server_specific_severity(monkeypatch):
    monkeypatch.setattr(
        "cogs.alerts.ALERT_CHANNELS",
        {"2491": {"critical": 111, "low": 222, "default": 333}},
    )
    monkeypatch.setattr("cogs.alerts.ALERT_CHANNEL_ID", 999)
    assert resolve_alert_channel_id("2491", AlertState.CRITICAL) == 111
    assert resolve_alert_channel_id("2491", AlertState.LOW) == 222
    assert resolve_alert_channel_id("2491", AlertState.VERY_LOW) == 333  # default
    assert resolve_alert_channel_id("9999", AlertState.CRITICAL) == 999  # global


def test_resolve_alert_channel_default_bucket(monkeypatch):
    monkeypatch.setattr(
        "cogs.alerts.ALERT_CHANNELS",
        {"_default": {"critical": 100, "default": 200}},
    )
    monkeypatch.setattr("cogs.alerts.ALERT_CHANNEL_ID", 999)
    assert resolve_alert_channel_id("2491", AlertState.CRITICAL) == 100
    assert resolve_alert_channel_id("2491", AlertState.LOW) == 200
