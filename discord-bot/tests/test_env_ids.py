"""Channel/role ids come from Railway env vars; alerts reach the channel."""

import importlib
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import pytest


def _reload_config(monkeypatch, **env):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    import config
    return importlib.reload(config)


def test_ids_read_from_env_and_mentions_stripped(monkeypatch):
    cfg = _reload_config(
        monkeypatch,
        ALERT_CHANNEL_ID="<#111111111111111111>",
        LOG_CHANNEL_ID=" 222222222222222222 ",
        STATS_CHANNEL_ID="333",
        DEFAULT_ROLE="<@&444>",
        SERVER_ROLES="2491:555, 2175:<@&666>, bad",
    )
    assert cfg.ALERT_CHANNEL_ID == 111111111111111111
    assert cfg.LOG_CHANNEL_ID == 222222222222222222
    assert cfg.STATS_CHANNEL_ID == 333
    assert cfg.DEFAULT_ROLE == 444
    assert cfg.SERVER_ROLES == {"2491": 555, "2175": 666}
    for k in ("ALERT_CHANNEL_ID", "LOG_CHANNEL_ID", "STATS_CHANNEL_ID", "DEFAULT_ROLE", "SERVER_ROLES"):
        monkeypatch.delenv(k)
    importlib.reload(cfg)


def test_ran_out_label():
    from cogs.alerts import AlertState, _severity_message

    assert "RAN OUT" in _severity_message(AlertState.CRITICAL, "2491", "Gen1", 0.0, "<@&1>")
    assert "LOW" in _severity_message(AlertState.LOW, "2491", "Gen1", 0.2)


