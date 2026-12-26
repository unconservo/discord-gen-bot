"""/oao_stats must answer quickly even when the backend is slow."""

import asyncio
import time
from unittest.mock import patch

import pytest

from cogs import stats


@pytest.mark.asyncio
async def test_calls_run_in_parallel_and_slow_ones_are_capped():
    calls = []

    async def fake_get(url, params=None):
        calls.append(url)
        if "ratholes" in url and (params or {}).get("server") == "2175":
            await asyncio.sleep(5)  # one hung endpoint
        else:
            await asyncio.sleep(0.2)
        if "server_summary" in url:
            return {"dino_feed": 2, "spam_zones": 1}
        if "ratholes" in url:
            return [{}]
        return [{"name": "G", "server": "2491", "days": 0, "updated_at": None}]

    start = time.monotonic()
    with patch("cogs.stats.api_client") as fake, patch.object(stats, "STATS_TIMEOUT_SECONDS", 1):
        fake.get = fake_get
        embed = await stats.build_stats_embed()
    elapsed = time.monotonic() - start
    assert elapsed < 2  # 13 x 0.2s sequential would be 2.6s+, plus the hung call
    assert len(calls) == 2 * len(stats.SERVERS) + 1
    assert "partial" in embed.author.name
    f2491 = next(f for f in embed.fields if "2491" in f.name)
    assert "Ran out: **1**" in f2491.value and "Dino TPs: 2" in f2491.value


@pytest.mark.asyncio
async def test_no_partial_banner_when_all_answer():
    async def fake_get(url, params=None):
        return [] if "server_summary" not in url else {}

    with patch("cogs.stats.api_client") as fake:
        fake.get = fake_get
        embed = await stats.build_stats_embed()
    assert embed.author.name is None
