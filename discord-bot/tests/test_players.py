"""Regression tests for the Players / BattleMetrics tracker cog."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from cogs.players import (
    PlayersButton,
    _diff_rosters,
    _format_duration,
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
    def get(self, url, headers=None):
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
            {"type": "player", "id": "111", "attributes": {"name": "SurvivorBob"}},
            {"type": "player", "id": "222", "attributes": {"name": "TastierGem"}},
            {
                "type": "session",
                "id": "s1",
                "attributes": {"start": "2026-02-10T18:00:00Z", "stop": None},
                "relationships": {"player": {"data": {"type": "player", "id": "111"}}},
            },
            {
                "type": "session",
                "id": "s2",
                "attributes": {"start": "2026-02-10T18:30:00Z", "stop": None},
                "relationships": {"player": {"data": {"type": "player", "id": "222"}}},
            },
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
    details = result["player_details"]
    assert details["SurvivorBob"]["id"] == "111"
    assert details["SurvivorBob"]["bm_url"].endswith("/players/111")
    assert details["SurvivorBob"]["session_start"] == "2026-02-10T18:00:00Z"
    assert details["TastierGem"]["id"] == "222"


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
    assert result["player_details"] == {}


# ---------------------------------------------------------------------------
# build_players_embed
# ---------------------------------------------------------------------------
def test_players_embed_lists_roster_with_bm_link():
    data = {
        "name": "EU-PVP-Aberration2491",
        "status": "online",
        "count": 2,
        "max": 70,
        "players": ["Alpha", "Bravo"],
        "player_details": {
            "Alpha": {
                "id": "1",
                "session_start": "",
                "bm_url": "https://www.battlemetrics.com/players/1",
            },
            "Bravo": {
                "id": "2",
                "session_start": "",
                "bm_url": "https://www.battlemetrics.com/players/2",
            },
        },
    }
    embed = build_players_embed("2491", data)
    assert embed.title == "Server 2491 — Players Online"
    combined = " ".join(f.value for f in embed.fields)
    assert "Alpha" in combined and "Bravo" in combined
    assert "battlemetrics.com/players/1" in combined
    assert "2/70" in embed.description


def test_players_embed_empty_roster_online():
    data = {"name": "x", "status": "online", "count": 0, "max": 70, "players": [], "player_details": {}}
    embed = build_players_embed("2491", data)
    combined = " ".join(f.value for f in embed.fields)
    assert "No players online" in combined


def test_players_embed_hints_missing_token_when_count_but_no_list(monkeypatch):
    """Regression: when BM returns count>0 but no player list, tell the user
    the BATTLEMETRICS_TOKEN env var is missing."""
    from cogs import players as players_mod

    monkeypatch.setattr(players_mod, "BATTLEMETRICS_TOKEN", None)
    data = {
        "name": "x",
        "status": "online",
        "count": 3,
        "max": 70,
        "players": [],
        "player_details": {},
    }
    embed = build_players_embed("2491", data)
    combined = " ".join(f.value for f in embed.fields)
    assert "BATTLEMETRICS_TOKEN" in combined
    assert "battlemetrics.com/developers/token" in combined


def test_players_embed_offline_message():
    data = {"name": "x", "status": "offline", "count": 0, "max": 70, "players": [], "player_details": {}}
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
# _format_duration
# ---------------------------------------------------------------------------
def test_format_duration_hours_and_minutes(monkeypatch):
    import datetime as dt
    from cogs import players as players_mod

    fixed_now = dt.datetime(2026, 2, 10, 20, 15, 0, tzinfo=dt.timezone.utc)

    class FakeDatetime(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return fixed_now

    monkeypatch.setattr(players_mod.dt, "datetime", FakeDatetime)

    assert _format_duration("2026-02-10T18:00:00Z") == "2h 15m"
    assert _format_duration("2026-02-10T20:00:00Z") == "15m"
    assert _format_duration("") == "unknown"
    assert _format_duration("not-a-date") == "unknown"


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
                "player_details": {
                    "A": {"id": "1", "session_start": "", "bm_url": "https://www.battlemetrics.com/players/1"},
                    "B": {"id": "2", "session_start": "", "bm_url": "https://www.battlemetrics.com/players/2"},
                    "C": {"id": "3", "session_start": "", "bm_url": "https://www.battlemetrics.com/players/3"},
                },
            }
        ),
    ):
        await btn.callback(interaction)

    interaction.edit_original_response.assert_awaited_once()
    kwargs = interaction.edit_original_response.call_args.kwargs
    embed = kwargs["embed"]
    assert "3/70" in embed.description
    combined = " ".join(f.value for f in embed.fields)
    assert "battlemetrics.com/players/1" in combined
