"""Regression: stats snapshot embed must include ratholes count."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from cogs.stats import build_stats_embed
from config import API_GET, API_RATHOLES, API_SERVER_SUMMARY, SERVERS


@pytest.mark.asyncio
async def test_stats_embed_includes_ratholes_per_server_and_total():
    """User reported: the auto-posted stats snapshot did not show ratholes."""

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

    # Each server row must mention Ratholes.
    for field in embed.fields:
        assert "Ratholes" in field.value, f"missing on {field.name}"

    # First two servers should show their real counts.
    first = next(f for f in embed.fields if f.name == f"Server {SERVERS[0]}")
    assert "Ratholes: 2" in first.value
    second = next(f for f in embed.fields if f.name == f"Server {SERVERS[1]}")
    assert "Ratholes: 1" in second.value

    # Description must include the total (2 + 1 = 3).
    assert "Ratholes:** 3" in embed.description or "Ratholes: 3" in embed.description
