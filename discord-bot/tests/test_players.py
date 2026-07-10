"""Regression tests for the Players / BattleMetrics tracker cog."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import discord
import pytest

from cogs.players import (
    PlayersButton,
    _diff_rosters,
    build_players_embed,
    fetch_bm_server,
)


# ---------------------------------------------------------------------------
# fetch_bm_server — HTTP call is mocked at the aiohttp session level.
# ---------------------------------------------------------------------------
class _FakeResp:
    def __init__(self, payload):
        self._payload = payload
    async def json(self, content_type=None):
        return self._payload
    async def __aenter__(self):
        return self
    async def __aexit__(self, exc_type, exc, tb):
        return False


class _FakeSession:
    def __init__(self, payload):
        self._payload = payload
    def get(self, url):
        return _FakeResp(self._payload)
    async def __aenter__(self):
        return self
    async def __aexit__(self, exc_type, exc, tb):
        return False


@pytest.mark.asyncio
async def test_fetch_bm_server_normalises_payload():
    payload = {
        "data": {
            "attributes": {
                "name": "EU-PVP-Aberration2491",
                "status": "online",
                "players": 2,
                "maxPlayers": 70,
            }
        },
        "included": [
            {"type": "player", "attributes": {"name": "SurvivorBob"}},
            {"type": "player", "attributes": {"name": "TastierGem"}},
            {"type": "other", "attributes": {"name": "ignore-me"}},
        ],
    }
    with patch("aiohttp.ClientSession", return_value=_FakeSession(payload)):
        result = await fetch_bm_server("36881527")

    assert result["name"] == "EU-PVP-Aberration2491"
    assert result["status"] == "online"
    assert result["count"] == 2
    assert result["max"] == 70
    assert result["players"] == ["SurvivorBob", "TastierGem"]


@pytest.mark.asyncio
async def test_fetch_bm_server_returns_error_shape_on_failure():
    with patch(
        "aiohttp.ClientSession",
        side_effect=RuntimeError("network down"),
    ):
        result = await fetch_bm_server("99999")
    assert result["status"] == "error"
    assert result["count"] == 0
    assert result["players"] == []


# ---------------------------------------------------------------------------
# build_players_embed
# ---------------------------------------------------------------------------
def test_players_embed_lists_roster():
    data = {
        "name": "EU-PVP-Aberration2491",
        "status": "online",
        "count": 2,
        "max": 70,
        "players": ["Alpha", "Bravo"],
    }
    embed = build_players_embed("2491", data)
    assert embed.title == "Server 2491 — Players Online"
    combined = " ".join(f.value for f in embed.fields)
    assert "Alpha" in combined and "Bravo" in combined
    assert "2/70" in embed.description


def test_players_embed_empty_roster_online():
    data = {"name": "x", "status": "online", "count": 0, "max": 70, "players": []}
    embed = build_players_embed("2491", data)
    combined = " ".join(f.value for f in embed.fields)
    assert "No players online" in combined


def test_players_embed_offline_message():
    data = {"name": "x", "status": "offline", "count": 0, "max": 70, "players": []}
    embed = build_players_embed("2491", data)
    combined = " ".join(f.value for f in embed.fields)
    assert "offline" in combined.lower() or "unreachable" in combined.lower()


# ---------------------------------------------------------------------------
# _diff_rosters helper
# ---------------------------------------------------------------------------
def test_diff_rosters_detects_joins_and_leaves():
    joined, left = _diff_rosters({"A", "B"}, {"B", "C"})
    assert joined == ["C"]
    assert left == ["A"]


def test_diff_rosters_empty_when_no_change():
    joined, left = _diff_rosters({"A", "B"}, {"A", "B"})
    assert joined == [] and left == []


# ---------------------------------------------------------------------------
# PlayersButton.callback — end-to-end using mocks
# ---------------------------------------------------------------------------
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
            return_value={
                "name": "EU-PVP-Aberration2491",
                "status": "online",
                "count": 3,
                "max": 70,
                "players": ["A", "B", "C"],
            }
        ),
    ):
        await btn.callback(interaction)

    interaction.edit_original_response.assert_awaited_once()
    kwargs = interaction.edit_original_response.call_args.kwargs
    embed = kwargs["embed"]
    assert "3/70" in embed.description
