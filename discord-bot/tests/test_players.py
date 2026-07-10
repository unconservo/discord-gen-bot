"""Regression tests for the Players / BattleMetrics tracker cog."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from cogs.players import (
    PlayersButton,
    _diff_rosters,
    _format_duration,
    build_players_embed,
    fetch_a2s_via_relay,
    fetch_bm_server,
    fetch_server_players,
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
    to set RELAY_URL (preferred) or BATTLEMETRICS_TOKEN env var."""
    from cogs import players as players_mod

    monkeypatch.setattr(players_mod, "BATTLEMETRICS_TOKEN", None)
    monkeypatch.setattr(players_mod, "RELAY_URL", None)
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
    assert "RELAY_URL" in combined or "BATTLEMETRICS_TOKEN" in combined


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
        "cogs.players.fetch_server_players",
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
                "source": "battlemetrics",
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


# ---------------------------------------------------------------------------
# fetch_a2s_via_relay
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_relay_returns_none_when_not_configured(monkeypatch):
    from cogs import players as players_mod

    monkeypatch.setattr(players_mod, "RELAY_URL", None)
    monkeypatch.setattr(players_mod, "RELAY_API_KEY", None)
    assert await fetch_a2s_via_relay("2491") is None


@pytest.mark.asyncio
async def test_relay_returns_none_when_no_endpoint(monkeypatch):
    from cogs import players as players_mod

    monkeypatch.setattr(players_mod, "RELAY_URL", "http://relay:8765")
    monkeypatch.setattr(players_mod, "RELAY_API_KEY", "k")
    monkeypatch.setattr(players_mod, "ARK_SERVER_ENDPOINTS", {})
    assert await fetch_a2s_via_relay("9999") is None


class _FakeRelayResp:
    def __init__(self, payload, status=200):
        self._payload = payload
        self.status = status
    async def json(self, content_type=None):
        return self._payload
    async def __aenter__(self):
        return self
    async def __aexit__(self, *a):
        return False


class _FakeRelaySession:
    def __init__(self, payload, status=200):
        self._payload = payload
        self._status = status
        self.last_url = None
        self.last_headers = None
        self.last_params = None
    def get(self, url, params=None, headers=None):
        self.last_url = url
        self.last_params = params
        self.last_headers = headers
        return _FakeRelayResp(self._payload, self._status)
    async def __aenter__(self):
        return self
    async def __aexit__(self, *a):
        return False


@pytest.mark.asyncio
async def test_relay_normalises_payload(monkeypatch):
    from cogs import players as players_mod

    monkeypatch.setattr(players_mod, "RELAY_URL", "http://relay:8765")
    monkeypatch.setattr(players_mod, "RELAY_API_KEY", "secret")

    relay_payload = {
        "status": "ok",
        "server_name": "EU-PVP-Aberration2491",
        "player_count": 2,
        "max_players": 70,
        "map": "Aberration_WP",
        "players": [
            {"name": "Alpha", "duration_seconds": 3600, "score": 0},
            {"name": "Bravo", "duration_seconds": 900, "score": 0},
        ],
    }
    fake_session = _FakeRelaySession(relay_payload)

    with patch("aiohttp.ClientSession", return_value=fake_session):
        result = await fetch_a2s_via_relay("2491")

    assert result is not None
    assert result["source"] == "a2s"
    assert result["count"] == 2
    assert result["max"] == 70
    assert result["players"] == ["Alpha", "Bravo"]
    assert "Alpha" in result["player_details"]
    # X-API-Key header must be sent
    assert fake_session.last_headers == {"X-API-Key": "secret"}
    # IP + port param must come from ARK_SERVER_ENDPOINTS["2491"]
    assert fake_session.last_params["ip"] == "5.62.112.81"
    assert str(fake_session.last_params["port"]) == "7785"


@pytest.mark.asyncio
async def test_relay_returns_none_on_error_status(monkeypatch):
    from cogs import players as players_mod

    monkeypatch.setattr(players_mod, "RELAY_URL", "http://relay:8765")
    monkeypatch.setattr(players_mod, "RELAY_API_KEY", "secret")

    fake_session = _FakeRelaySession({"status": "error"}, status=502)
    with patch("aiohttp.ClientSession", return_value=fake_session):
        assert await fetch_a2s_via_relay("2491") is None


# ---------------------------------------------------------------------------
# fetch_server_players — dispatcher (relay first, BM fallback)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_fetch_server_players_prefers_relay(monkeypatch):
    relay_data = {"name": "n", "status": "online", "count": 1, "max": 70,
                  "players": ["Alpha"], "player_details": {}, "source": "a2s"}
    with patch(
        "cogs.players.fetch_a2s_via_relay",
        new=AsyncMock(return_value=relay_data),
    ), patch(
        "cogs.players.fetch_bm_server",
        new=AsyncMock(side_effect=AssertionError("should not fall back")),
    ):
        result = await fetch_server_players("2491")
    assert result["source"] == "a2s"


@pytest.mark.asyncio
async def test_fetch_server_players_falls_back_to_bm(monkeypatch):
    bm_data = {"name": "n", "status": "online", "count": 1, "max": 70,
               "players": [], "player_details": {}}
    with patch(
        "cogs.players.fetch_a2s_via_relay",
        new=AsyncMock(return_value=None),
    ), patch(
        "cogs.players.fetch_bm_server",
        new=AsyncMock(return_value=bm_data),
    ):
        result = await fetch_server_players("2491")
    assert result["source"] == "battlemetrics"
