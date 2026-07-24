"""Regression tests for the stats snapshot embed."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from cogs.stats import build_stats_embed
from config import API_GET, API_RATHOLES, API_SERVER_SUMMARY, SERVERS


@pytest.mark.asyncio
async def test_stats_embed_title_and_footer():
    async def fake_get(url, params=None):
        return {} if url != API_GET else []

    with patch("cogs.stats.api_client") as fake_client:
        fake_client.get = AsyncMock(side_effect=fake_get)
        embed = await build_stats_embed()

    assert embed.title == "OAO Servers Snapshot"
    assert embed.footer.text is not None
    assert "min" in embed.footer.text.lower()


@pytest.mark.asyncio
async def test_stats_embed_colour_codes_servers_by_generator_state():
    async def fake_get(url, params=None):
        server = (params or {}).get("server") if params else None
        if url == API_SERVER_SUMMARY:
            if server == SERVERS[0]:
                return {"generators": 10, "critical": 3, "low": 1, "healthy": 6,
                        "dino_feed": 0, "spam_zones": 0}
            if server == SERVERS[1]:
                return {"generators": 10, "critical": 0, "low": 5, "healthy": 5,
                        "dino_feed": 0, "spam_zones": 0}
            if server == SERVERS[2]:
                return {"generators": 10, "critical": 0, "low": 0, "healthy": 10,
                        "dino_feed": 0, "spam_zones": 0}
            return {}
        if url in (API_RATHOLES, API_GET):
            return []
        return []

    with patch("cogs.stats.api_client") as fake_client:
        fake_client.get = AsyncMock(side_effect=fake_get)
        embed = await build_stats_embed()

    field_names = [f.name for f in embed.fields if "Server " in f.name]
    assert any("\N{LARGE RED CIRCLE}" in n and SERVERS[0] in n for n in field_names)
    assert any("\N{LARGE YELLOW CIRCLE}" in n and SERVERS[1] in n for n in field_names)
    assert any("\N{LARGE GREEN CIRCLE}" in n and SERVERS[2] in n for n in field_names)
    assert any("\N{MEDIUM WHITE CIRCLE}" in n for n in field_names)


@pytest.mark.asyncio
async def test_stats_embed_includes_ratholes_per_server_and_total():
    per_server_ratholes = {
        SERVERS[0]: [{"rathole_name": "A"}, {"rathole_name": "B"}],
        SERVERS[1]: [{"rathole_name": "C"}],
    }

    async def fake_get(url, params=None):
        if url == API_SERVER_SUMMARY:
            server = (params or {}).get("server")
            return {
                "generators": 10,
                "critical": 1,
                "low": 2,
                "healthy": 7,
                "dino_feed": 3,
                "spam_zones": 4,
            } if server else {}
        if url == API_RATHOLES:
            server = (params or {}).get("server")
            return per_server_ratholes.get(server, [])
        if url == API_GET:
            return []
        return []

    with patch("cogs.stats.api_client") as fake_client:
        fake_client.get = AsyncMock(side_effect=fake_get)
        embed = await build_stats_embed()

    server_fields = [f for f in embed.fields if "Server " in f.name]
    for field in server_fields:
        assert "Ratholes" in field.value, f"missing on {field.name}"
        # Regression: 'Players:' line must be gone (BM went paid, removed).
        assert "Players:" not in field.value, f"players line lingered on {field.name}"

    first = next(f for f in embed.fields if f"Server {SERVERS[0]}" in f.name)
    assert "Ratholes: 2" in first.value
    second = next(f for f in embed.fields if f"Server {SERVERS[1]}" in f.name)
    assert "Ratholes: 1" in second.value

    assert "Ratholes:** 3" in embed.description or "Ratholes: 3" in embed.description
    # Regression: 'Players online:' line must be gone.
    assert "Players online" not in embed.description
