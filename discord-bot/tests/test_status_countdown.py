"""Server Status counts generators the same way as alerts (count down from last refuel)."""

import datetime as dt
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from utils import now_utc


def _iso(days_ago):
    return (now_utc() - dt.timedelta(days=days_ago)).replace(tzinfo=None).isoformat(sep=" ")


GENS = [
    {"name": "Old", "server": "2491", "days": "179", "updated_at": _iso(187)},   # ran out
    {"name": "Soon", "server": "2491", "days": "10", "updated_at": _iso(7)},     # 3d -> critical
    {"name": "Mid", "server": "2491", "days": "20", "updated_at": _iso(12)},     # 8d -> low
    {"name": "Fresh", "server": "2491", "days": "179", "updated_at": _iso(1)},   # healthy
    {"name": "Other", "server": "2175", "days": "1", "updated_at": _iso(5)},
]


def test_count_generators_counts_down():
    from cogs.stats import count_generators

    c = count_generators(GENS, "2491")
    assert c == {"generators": 4, "critical": 2, "low": 1, "healthy": 1, "ran_out": 1}
    assert count_generators({"error": 1}, "2491") is None


@pytest.mark.asyncio
async def test_server_status_uses_bot_counts_not_php_raw():
    from cogs.dashboard import ServerButton

    php = {"generators": 4, "critical": 0, "low": 0, "healthy": 4, "dino_feed": 1, "spam_zones": 1}

    async def fake_get(url, params=None):
        if "server_summary" in url:
            return php
        if "ratholes" in url:
            return [{}, {}]
        return GENS

    i = SimpleNamespace(response=SimpleNamespace(defer=AsyncMock()), edit_original_response=AsyncMock())
    with patch("cogs.dashboard.api_client") as fake, patch("cogs.zones.warm"):
        fake.get = fake_get
        await ServerButton("2491").callback(i)
    embed = i.edit_original_response.call_args.kwargs["embed"]
    gens = embed.fields[0].value
    assert "Total: 4" in gens and "Ran out: 1" in gens and "Critical: 2" in gens
    assert "Low: 1" in gens and "Healthy: 1" in gens
    assert "TP Locations: 1" in embed.fields[1].value


def test_generator_dashboard_footer_counts_down():
    from cogs.generators import build_embed

    footer = build_embed([g for g in GENS if g["server"] == "2491"], 0).footer.text
    assert "Critical: 2" in footer and "Low: 1" in footer and "Healthy: 1" in footer
