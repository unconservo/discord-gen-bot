"""Search-tab Discord limits, test alert, reminders, /oao_find."""

import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import pytest


def _gens(n_subzones=40, dup=True):
    rows = [{"name": f"G{i}", "server": ["2491", "2175"][i % 2], "subzone": f"zone {i}", "days": i}
            for i in range(n_subzones)]
    if dup:
        rows.append({"name": "G1", "server": "2513", "subzone": "", "days": 1})
    return rows


def _check_view_limits(view):
    for c in view.children:
        if isinstance(c, discord.ui.Select):
            vals = [o.value for o in c.options]
            assert 1 <= len(vals) <= 25
            assert len(vals) == len(set(vals))
            assert all(1 <= len(o.label) <= 100 for o in c.options)


def test_search_tab_respects_discord_limits_with_many_subzones_and_duplicates():
    from cogs.generators import MainView

    for tab in ("dashboard", "search", "tools"):
        for sf in (None, "2491"):
            v = MainView(_gens(), 0, tab, sf, None)
            _check_view_limits(v)
            v.to_components()


def test_subzone_placeholder_hints_when_too_many():
    from cogs.generators import SubzoneSelect

    assert "pick a server" in SubzoneSelect(_gens(), None).placeholder


def test_tools_tab_has_test_alert():
    from cogs.generators import MainView, TestAlertButton

    assert any(isinstance(c, TestAlertButton) for c in MainView([], 0, "tools").children)


@pytest.mark.asyncio
async def test_send_test_alert_paths():
    from cogs import alerts

    bot = MagicMock()
    with patch.object(alerts, "ALERT_CHANNEL_ID", 0), patch.object(alerts, "ALERT_CHANNELS", {}):
        assert "not set" in await alerts.send_test_alert(bot, "me")
    bot.get_channel.return_value = None
    with patch.object(alerts, "ALERT_CHANNEL_ID", 5), patch.object(alerts, "ALERT_CHANNELS", {}):
        assert "not found" in await alerts.send_test_alert(bot, "me")
    ch = MagicMock(spec=discord.TextChannel)
    ch.send = AsyncMock()
    ch.mention = "#alerts"
    bot.get_channel.return_value = ch
    with patch.object(alerts, "ALERT_CHANNEL_ID", 5), patch.object(alerts, "ALERT_CHANNELS", {}), \
            patch.object(alerts, "DEFAULT_ROLE", 9):
        assert "sent" in await alerts.send_test_alert(bot, "me")
    assert "<@&9>" in ch.send.call_args.args[0] and "[TEST]" in ch.send.call_args.args[0]


@pytest.mark.asyncio
async def test_critical_reminder_after_interval_only():
    from cogs import alerts
    from state import state

    ch = MagicMock(spec=discord.TextChannel)
    ch.id = 1
    ch.send = AsyncMock(return_value=MagicMock())
    bot = MagicMock()
    bot.get_channel.return_value = ch
    cog = alerts.AlertsCog.__new__(alerts.AlertsCog)
    cog.bot = bot
    state.last_alerts.clear()
    row = {"name": "G", "server": "2491", "days": 0.0, "updated_at": None}
    with patch.object(alerts, "ALERT_CHANNEL_ID", 1), patch.object(alerts, "DEFAULT_ROLE", 3):
        await cog._process_row(row)          # first alert
        await cog._process_row(row)          # too soon -> no reminder
        assert ch.send.await_count == 1
        state.last_alerts["G"]["pinged_at"] = time.monotonic() - 3601
        await cog._process_row(row)          # reminder
        assert ch.send.await_count == 2
        assert ch.send.call_args.args[0].startswith("Reminder:")
        assert "RAN OUT" in ch.send.call_args.args[0]
    state.last_alerts.clear()


@pytest.mark.asyncio
async def test_oao_find_searches_all_types_and_servers():
    from cogs import find

    async def fake_get(url, params=None):
        server = (params or {}).get("server")
        if url == find.API_GET:
            return [{"name": "Cave Gen", "server": "2491", "subzone": "North"}]
        if url == find.API_TP_CHECK and server == "2175":
            return [{"tp_name": "Cave TP", "zone": "South"}]
        if url == find.API_RATHOLES and server == "2513":
            return [{"rathole_name": "Big Cave", "zone": "West"}, {"rathole_name": "Other"}]
        return {"error": "x"} if url == find.API_SPAM_ZONES else []

    with patch("cogs.find.api_client") as fake:
        fake.get = fake_get
        found = await find.search_all("cave")
    assert len(found["Generators"]) == 1
    assert found["TP Checks"][0][0] == "2175"
    assert [r["rathole_name"] for _, r in found["Ratholes"]] == ["Big Cave"]
    e = find.build_find_embed("cave", found)
    text = " ".join(f.value for f in e.fields)
    assert "Cave Gen" in text and "`2175`" in text and "Big Cave" in text and "Other" not in text
    assert "No matches" in find.build_find_embed("zzz", {"Generators": []}).description


@pytest.mark.asyncio
async def test_oao_find_command_defers_first():
    from cogs.find import FindCog

    order = []

    async def defer(**k):
        order.append("defer")

    i = SimpleNamespace(response=SimpleNamespace(defer=defer), followup=SimpleNamespace(send=AsyncMock()))
    with patch("cogs.find.search_all", new=AsyncMock(return_value={"Generators": []})):
        await FindCog.oao_find.callback(FindCog(MagicMock()), i, "cave")
    assert order == ["defer"]
    i.followup.send.assert_awaited()
