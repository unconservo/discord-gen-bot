"""Regression tests for the count-only Players cog."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from cogs.players import PlayersButton, build_players_embed, fetch_bm_server


class _FakeResp:
    def __init__(self, payload):
        self._payload = payload
    async def json(self, content_type=None):
        return self._payload
    async def __aenter__(self):
        return self
    async def __aexit__(self, *a):
        return False


class _FakeSession:
    def __init__(self, payload):
        self._payload = payload
    def get(self, url):
        return _FakeResp(self._payload)
    async def __aenter__(self):
        return self
    async def __aexit__(self, *a):
        return False


@pytest.mark.asyncio
async def test_fetch_bm_server_returns_count_only():
    payload = {
        "data": {
            "attributes": {
                "name": "EU-PVP-Aberration2491",
                "status": "online",
                "players": 5,
                "maxPlayers": 70,
            }
        }
    }
    with patch("aiohttp.ClientSession", return_value=_FakeSession(payload)):
        result = await fetch_bm_server("36881527")

    assert result["name"] == "EU-PVP-Aberration2491"
    assert result["status"] == "online"
    assert result["count"] == 5
    assert result["max"] == 70


@pytest.mark.asyncio
async def test_fetch_bm_server_returns_error_shape_on_failure():
    with patch("aiohttp.ClientSession", side_effect=RuntimeError("network")):
        result = await fetch_bm_server("99999")
    assert result["status"] == "error"
    assert result["count"] == 0


def test_players_embed_shows_count_and_bm_link():
    data = {"name": "EU-PVP-Aberration2491", "status": "online", "count": 5, "max": 70}
    embed = build_players_embed("2491", data, bm_id="36881527")
    assert "5/70" in embed.description
    combined = " ".join(f.value for f in embed.fields)
    assert "battlemetrics.com/servers/arksa/36881527" in combined
    assert "Steam Datagram Relay" in combined  # explains why we don't show names


def test_players_embed_offline_status_uses_red():
    data = {"name": "x", "status": "offline", "count": 0, "max": 70}
    embed = build_players_embed("2491", data, bm_id="36881527")
    assert embed.color.value == 0xE74C3C


@pytest.mark.asyncio
async def test_players_button_renders_embed():
    btn = PlayersButton(server="2491")
    interaction = MagicMock()
    interaction.response = MagicMock()
    interaction.response.defer = AsyncMock()
    interaction.edit_original_response = AsyncMock()
    interaction.followup = MagicMock()
    interaction.followup.send = AsyncMock()

    with patch(
        "cogs.players.fetch_bm_server",
        new=AsyncMock(
            return_value={"name": "x", "status": "online", "count": 3, "max": 70}
        ),
    ):
        await btn.callback(interaction)

    interaction.edit_original_response.assert_awaited_once()
    embed = interaction.edit_original_response.call_args.kwargs["embed"]
    assert "3/70" in embed.description


@pytest.mark.asyncio
async def test_players_button_missing_bm_id_sends_ephemeral():
    btn = PlayersButton(server="9999")  # not in BATTLEMETRICS_IDS
    interaction = MagicMock()
    interaction.response = MagicMock()
    interaction.response.defer = AsyncMock()
    interaction.followup = MagicMock()
    interaction.followup.send = AsyncMock()
    await btn.callback(interaction)
    interaction.followup.send.assert_awaited_once()
    kwargs = interaction.followup.send.call_args.kwargs
    assert kwargs.get("ephemeral") is True
