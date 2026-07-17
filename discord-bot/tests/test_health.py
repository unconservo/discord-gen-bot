"""Regression tests for the /oao_ping health command."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from cogs.health import HealthCog, _ping


class _FakeResp:
    def __init__(self, status):
        self.status = status
    async def read(self):
        return b""
    async def __aenter__(self):
        return self
    async def __aexit__(self, *a):
        return False


class _FakeSession:
    def __init__(self, status):
        self._status = status
    def get(self, url, params=None):
        return _FakeResp(self._status)
    async def __aenter__(self):
        return self
    async def __aexit__(self, *a):
        return False


@pytest.mark.asyncio
async def test_ping_returns_ok_on_200():
    with patch("aiohttp.ClientSession", return_value=_FakeSession(200)):
        status, latency = await _ping("http://x", {})
    assert status.startswith("OK")
    assert latency >= 0


@pytest.mark.asyncio
async def test_ping_returns_http_on_5xx():
    with patch("aiohttp.ClientSession", return_value=_FakeSession(502)):
        status, _ = await _ping("http://x", {})
    assert status == "HTTP 502"


@pytest.mark.asyncio
async def test_ping_returns_error_on_exception():
    with patch("aiohttp.ClientSession", side_effect=RuntimeError("boom")):
        status, _ = await _ping("http://x", {})
    assert status.startswith("ERROR")


@pytest.mark.asyncio
async def test_oao_ping_shows_red_when_any_endpoint_bad():
    cog = HealthCog(bot=MagicMock())
    interaction = MagicMock()
    interaction.response = MagicMock()
    interaction.response.defer = AsyncMock()
    interaction.followup = MagicMock()
    interaction.followup.send = AsyncMock()

    ping_results = [("OK (200)", 42), ("HTTP 502", 800), ("OK (200)", 30), ("OK (200)", 60)]
    with patch("cogs.health._ping", new=AsyncMock(side_effect=ping_results)):
        # Access the underlying command callback (app_command wraps it).
        await cog.oao_ping.callback(cog, interaction)

    interaction.followup.send.assert_awaited_once()
    embed = interaction.followup.send.call_args.kwargs["embed"]
    assert embed.color.value == 0xE74C3C
    assert "unhealthy" in embed.footer.text.lower()


@pytest.mark.asyncio
async def test_oao_ping_shows_green_when_all_healthy():
    cog = HealthCog(bot=MagicMock())
    interaction = MagicMock()
    interaction.response = MagicMock()
    interaction.response.defer = AsyncMock()
    interaction.followup = MagicMock()
    interaction.followup.send = AsyncMock()

    with patch("cogs.health._ping", new=AsyncMock(return_value=("OK (200)", 50))):
        await cog.oao_ping.callback(cog, interaction)

    embed = interaction.followup.send.call_args.kwargs["embed"]
    assert embed.color.value == 0x2ECC71
    assert "healthy" in embed.footer.text.lower()
