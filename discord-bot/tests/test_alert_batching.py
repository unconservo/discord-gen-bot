"""Alerts: one combined message per server, reminders, resolves."""

import time
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import pytest

from cogs import alerts
from state import state


@pytest.fixture
def cog():
    ch = MagicMock(spec=discord.TextChannel)
    ch.id = 1
    ch.send = AsyncMock()
    bot = MagicMock()
    bot.get_channel.return_value = ch
    c = alerts.AlertsCog.__new__(alerts.AlertsCog)
    c.bot = bot
    c.ch = ch
    state.last_alerts.clear()
    state.last_refuel_user.clear()
    alerts._last_reminder.clear()
    with patch.object(alerts, "ALERT_CHANNEL_ID", 1), patch.object(alerts, "ALERT_CHANNELS", {}), \
            patch.object(alerts, "DEFAULT_ROLE", 7), patch.object(alerts, "SERVER_ROLES", {}):
        yield c
    state.last_alerts.clear()
    alerts._last_reminder.clear()


def _g(name, server, days):
    return {"name": name, "server": server, "days": days, "updated_at": None}


@pytest.mark.asyncio
async def test_one_message_per_server_grouped_by_severity(cog):
    rows = [_g("A", "2491", 0), _g("B", "2491", 0), _g("C", "2491", 0.05),
            _g("D", "2491", 0.4), _g("E", "2491", 0.9), _g("F", "2175", 0), _g("H", "2491", 50)]
    await cog._process_rows(rows)
    assert cog.ch.send.await_count == 2
    texts = [c.args[0] for c in cog.ch.send.call_args_list]
    t2491 = next(t for t in texts if "[2491]" in t)
    assert "<@&7>" in t2491 and "5 generator(s)" in t2491
    assert "**RAN OUT:** A, B" in t2491
    assert "**CRITICAL:** C" in t2491 and "**VERY LOW:** D" in t2491 and "**LOW:** E" in t2491
    assert "H" not in t2491.split("\n", 1)[1]


@pytest.mark.asyncio
async def test_no_repeat_until_state_changes_then_reminder_hourly(cog):
    rows = [_g("A", "2491", 0), _g("E", "2491", 0.9)]
    await cog._process_rows(rows)
    await cog._process_rows(rows)
    assert cog.ch.send.await_count == 1
    alerts._last_reminder["2491"] = time.monotonic() - 3601
    await cog._process_rows(rows)
    assert cog.ch.send.await_count == 2
    t = cog.ch.send.call_args.args[0]
    assert t.startswith("Reminder:") and "A" in t and "E" not in t
    await cog._process_rows(rows)
    assert cog.ch.send.await_count == 2


@pytest.mark.asyncio
async def test_reminders_disabled_with_zero(cog):
    with patch.object(alerts, "REMINDER_INTERVAL_MIN", 0):
        await cog._process_rows([_g("A", "2491", 0)])
        alerts._last_reminder["2491"] = 0
        await cog._process_rows([_g("A", "2491", 0)])
    assert cog.ch.send.await_count == 1


@pytest.mark.asyncio
async def test_resolve_is_combined_and_names_refueller(cog):
    await cog._process_rows([_g("A", "2491", 0), _g("B", "2491", 0)])
    state.last_refuel_user["A"] = "Bob"
    await cog._process_rows([_g("A", "2491", 30), _g("B", "2491", 30)])
    t = cog.ch.send.call_args.args[0]
    assert t.startswith("[ok] [2491] Back to healthy") and "**Bob**" in t and "B (" in t
    assert not state.last_alerts


@pytest.mark.asyncio
async def test_missing_channel_logs_and_skips(cog):
    cog.bot.get_channel.return_value = None
    await cog._process_rows([_g("A", "2491", 0)])
    cog.ch.send.assert_not_awaited()


@pytest.mark.asyncio
async def test_bad_rows_ignored(cog):
    await cog._process_rows([{"name": "X"}, {"days": 1}, "junk", _g("Y", "2491", "abc")])
    cog.ch.send.assert_not_awaited()


def test_long_batches_capped_to_discord_limit():
    items = [(alerts.AlertState.CRITICAL, f"Generator number {i}", 0) for i in range(300)]
    text = alerts._batch_text("2491", items)
    parts = alerts._chunks(text)
    assert len(parts) > 1 and all(len(p) <= 1900 for p in parts)
    joined = " ".join(parts)
    assert all(f"Generator number {i}" in joined for i in range(300))
