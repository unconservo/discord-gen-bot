"""Iteration 17 review: Search tab limits, TabButton, Test Alert, thresholds, reminders, /oao_find."""

import importlib
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import pytest


def _interaction():
    i = MagicMock()
    i.response.defer = AsyncMock()
    i.response.send_message = AsyncMock()
    i.edit_original_response = AsyncMock()
    i.followup.send = AsyncMock()
    return i


def _assert_limits(view):
    view.to_components()
    for c in view.children:
        if isinstance(c, discord.ui.Select):
            vals = [o.value for o in c.options]
            assert 1 <= len(vals) <= 25, (type(c).__name__, len(vals))
            assert len(vals) == len(set(vals)), (type(c).__name__, vals)
            assert all(1 <= len(o.label) <= 100 and len(o.value) <= 100 for o in c.options)


# ---------- MainView / _options limits ----------
def test_mainview_limits_with_none_empty_long_and_many_values():
    from cogs.generators import MainView

    rows = [{"name": None, "server": None, "subzone": None, "days": 1},
            {"name": "", "server": "2491", "subzone": "   ", "days": 2},
            {"name": "x" * 150, "server": "2491", "subzone": "y" * 150, "days": 3}]
    rows += [{"name": f"G{i % 7}", "server": str(2000 + i), "subzone": f"z{i}", "days": i}
             for i in range(60)]
    for tab in ("dashboard", "search", "tools"):
        for sf in (None, "2491", "2005", "missing"):
            for page in (0, 1, 50):
                _assert_limits(MainView(rows, page, tab, sf, None))
    for tab in ("dashboard", "search"):
        _assert_limits(MainView([], 0, tab, None))
        _assert_limits(MainView([], 0, tab, "2491", "zone"))


def test_options_placeholder_when_empty():
    from cogs.generators import _options

    opts = _options([None, "", "  "])
    assert [o.value for o in opts] == ["__none__"]
    assert len(_options([str(i) for i in range(100)])) == 25


def test_lead_value_collision():
    from cogs.generators import SubzoneSelect

    s = SubzoneSelect([{"name": "a", "server": "1", "subzone": "ALL", "days": 1}])
    vals = [o.value for o in s.options]
    assert len(vals) == len(set(vals))


# ---------- __none__ handling ----------
@pytest.mark.asyncio
async def test_none_placeholder_is_deferred_no_action():
    from cogs.generators import GeneratorSelect, SearchSelect

    for sel in (GeneratorSelect([]), SearchSelect([])):
        sel._values = ["__none__"]
        i = _interaction()
        await sel.callback(i)
        i.response.defer.assert_awaited_once()
        i.response.send_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_generator_select_real_value_opens_action_view():
    from cogs.generators import ActionView, MainView

    data = [{"name": "G1", "server": "2491", "subzone": "N", "days": 3}]
    v = MainView(data, 0, "dashboard")
    sel = next(c for c in v.children if type(c).__name__ == "GeneratorSelect")
    sel._values = ["G1"]
    i = _interaction()
    await sel.callback(i)
    av = i.response.send_message.call_args.kwargs["view"]
    assert isinstance(av, ActionView) and av.server == "2491" and av.current_subzone == "N"


# ---------- TabButton ----------
@pytest.mark.asyncio
async def test_tab_button_defers_first_and_reuses_view_data():
    from cogs import generators

    data = [{"name": f"G{i}", "server": "2491", "subzone": f"z{i}", "days": i} for i in range(40)]
    v = generators.MainView(data, 0, "dashboard")
    tab = next(c for c in v.children if getattr(c, "tab", None) == "search")
    i = _interaction()
    order = []
    i.response.defer.side_effect = lambda *a, **k: order.append("defer")
    with patch.object(generators, "api_client") as api:
        api.get = AsyncMock()
        await tab.callback(i)
        api.get.assert_not_awaited()
    assert order == ["defer"]
    new_view = i.edit_original_response.call_args.kwargs["view"]
    assert new_view.tab == "search" and new_view.data is data
    _assert_limits(new_view)


@pytest.mark.asyncio
async def test_tab_button_fetches_when_no_view_data_and_handles_http_error():
    from cogs import generators

    tab = generators.TabButton("Search", "search")
    i = _interaction()
    resp = MagicMock(status=400, reason="Bad")
    i.edit_original_response.side_effect = discord.HTTPException(resp, "Invalid Form Body")
    with patch.object(generators, "api_client") as api, \
            patch.object(generators.TabButton, "view", new=None, create=True):
        api.get = AsyncMock(return_value={"error": "x"})
        await tab.callback(i)
        api.get.assert_awaited()
    i.response.defer.assert_awaited_once()
    msg = i.followup.send.call_args.args[0]
    assert "Couldn't open search" in msg and i.followup.send.call_args.kwargs["ephemeral"]


# ---------- Test Alert ----------
@pytest.mark.asyncio
async def test_send_test_alert_forbidden_and_generic_error_and_no_role():
    from cogs import alerts

    ch = MagicMock(spec=discord.TextChannel)
    ch.mention = "#alerts"
    bot = MagicMock()
    bot.get_channel.return_value = ch
    resp = MagicMock(status=403, reason="Forbidden")
    with patch.object(alerts, "ALERT_CHANNEL_ID", 5), patch.object(alerts, "ALERT_CHANNELS", {}):
        ch.send = AsyncMock(side_effect=discord.Forbidden(resp, "no"))
        assert "isn't allowed" in await alerts.send_test_alert(bot, "me")
        ch.send = AsyncMock(side_effect=discord.HTTPException(MagicMock(status=500, reason="x"), "boom"))
        assert "failed" in await alerts.send_test_alert(bot, "me")
        ch.send = AsyncMock()
        with patch.object(alerts, "DEFAULT_ROLE", 0):
            assert "sent" in await alerts.send_test_alert(bot, "me")
        text = ch.send.call_args.args[0]
        assert "<@&" not in text and "  " not in text and "24h" in text and "12h" in text and "2h" in text


@pytest.mark.asyncio
async def test_test_alert_button_defers_and_reports():
    from cogs import generators

    i = _interaction()
    with patch("cogs.alerts.send_test_alert", new=AsyncMock(return_value="Test alert sent to #a.")):
        await generators.TestAlertButton().callback(i)
    i.response.defer.assert_awaited_once()
    assert i.followup.send.call_args.args[0] == "Test alert sent to #a."


# ---------- config thresholds ----------
def test_threshold_defaults_and_env_overrides(monkeypatch):
    import config

    for k in ("ALERT_LOW_HOURS", "ALERT_VERY_LOW_HOURS", "ALERT_CRITICAL_HOURS", "ALERT_REMINDER_MINUTES"):
        monkeypatch.delenv(k, raising=False)
    importlib.reload(config)
    assert (config.LOW_HOURS, config.VERY_LOW_HOURS, config.CRITICAL_HOURS) == (24.0, 12.0, 2.0)
    assert config.REMINDER_INTERVAL_MIN == 60.0
    monkeypatch.setenv("ALERT_LOW_HOURS", "36")
    monkeypatch.setenv("ALERT_VERY_LOW_HOURS", " 6 ")
    monkeypatch.setenv("ALERT_CRITICAL_HOURS", "bad")
    monkeypatch.setenv("ALERT_REMINDER_MINUTES", "0")
    importlib.reload(config)
    assert (config.LOW_HOURS, config.VERY_LOW_HOURS, config.CRITICAL_HOURS) == (36.0, 6.0, 2.0)
    assert config.REMINDER_INTERVAL_MIN == 0.0
    for k in ("ALERT_LOW_HOURS", "ALERT_VERY_LOW_HOURS", "ALERT_CRITICAL_HOURS", "ALERT_REMINDER_MINUTES"):
        monkeypatch.delenv(k, raising=False)
    importlib.reload(config)


def test_classify_boundaries():
    from cogs.alerts import AlertState, classify

    assert classify(24.01) == AlertState.HEALTHY
    assert classify(24) == AlertState.LOW
    assert classify(12) == AlertState.VERY_LOW
    assert classify(2.01) == AlertState.VERY_LOW
    assert classify(2) == AlertState.CRITICAL
    assert classify(0) == AlertState.CRITICAL


def test_severity_message_labels():
    from cogs.alerts import AlertState, _severity_message

    assert "RAN OUT" in _severity_message(AlertState.CRITICAL, "S", "G", 0, "<@&1>")
    assert "CRITICAL" in _severity_message(AlertState.CRITICAL, "S", "G", 0.05)
    assert "VERY LOW" in _severity_message(AlertState.VERY_LOW, "S", "G", 0.4)
    assert "<@&1> [S]" in _severity_message(AlertState.LOW, "S", "G", 0.9, "<@&1>")


# ---------- reminders ----------
def _cog(ch):
    from cogs import alerts

    bot = MagicMock()
    bot.get_channel.return_value = ch
    cog = alerts.AlertsCog.__new__(alerts.AlertsCog)
    cog.bot = bot
    return cog


def _channel():
    ch = MagicMock(spec=discord.TextChannel)
    ch.id = 1
    msg = MagicMock(spec=discord.Message)
    msg.channel = ch
    msg.edit = AsyncMock()
    ch.send = AsyncMock(return_value=msg)
    return ch, msg


@pytest.mark.asyncio
async def test_reminder_disabled_when_zero_and_skipped_without_channel():
    from cogs import alerts
    from state import state

    ch, _ = _channel()
    cog = _cog(ch)
    state.last_alerts.clear()
    row = {"name": "G", "server": "2491", "days": 0.05, "updated_at": None}
    with patch.object(alerts, "ALERT_CHANNEL_ID", 1), patch.object(alerts, "ALERT_CHANNELS", {}):
        await cog._process_row(row)
        state.last_alerts["G"]["pinged_at"] = time.monotonic() - 99999
        with patch.object(alerts, "REMINDER_INTERVAL_MIN", 0):
            await cog._process_row(row)
        assert ch.send.await_count == 1
        cog.bot.get_channel.return_value = None
        await cog._process_row(row)
        assert ch.send.await_count == 1
        cog.bot.get_channel.return_value = ch
        await cog._process_row(row)
        assert ch.send.await_count == 2 and "CRITICAL" in ch.send.call_args.args[0]
        assert "RAN OUT" not in ch.send.call_args.args[0]
        # pinged_at was refreshed -> immediate next check does not re-ping
        await cog._process_row(row)
        assert ch.send.await_count == 2
    state.last_alerts.clear()


@pytest.mark.asyncio
async def test_no_reminder_for_low_or_very_low_and_resolve_still_works():
    from cogs import alerts
    from state import state

    ch, msg = _channel()
    cog = _cog(ch)
    state.last_alerts.clear()
    low = {"name": "G", "server": "2491", "days": 0.9, "updated_at": None}  # 21.6h -> LOW
    with patch.object(alerts, "ALERT_CHANNEL_ID", 1), patch.object(alerts, "ALERT_CHANNELS", {}):
        await cog._process_row(low)
        state.last_alerts["G"]["pinged_at"] = time.monotonic() - 99999
        await cog._process_row(low)
        assert ch.send.await_count == 1
        await cog._process_row({**low, "days": 0.05})        # -> CRITICAL, same channel => edit
        assert state.last_alerts["G"]["state"] == "critical"
        state.last_alerts["G"]["pinged_at"] = time.monotonic() - 99999
        await cog._process_row({**low, "days": 0.05})        # reminder
        assert ch.send.call_args.args[0].startswith("Reminder:")
        await state.set_refuel_user("G", "bob")
        await cog._process_row({**low, "days": 5})          # resolved
        assert "resolved by **bob**" in msg.edit.call_args.kwargs["content"]
        assert "G" not in state.last_alerts
    state.last_alerts.clear()


@pytest.mark.asyncio
async def test_missing_pinged_at_triggers_reminder():
    from cogs import alerts
    from state import state

    ch, msg = _channel()
    cog = _cog(ch)
    state.last_alerts.clear()
    state.last_alerts["G"] = {"state": "critical", "message": msg}
    with patch.object(alerts, "ALERT_CHANNEL_ID", 1), patch.object(alerts, "ALERT_CHANNELS", {}):
        await cog._process_row({"name": "G", "server": "2491", "days": 0, "updated_at": None})
    assert ch.send.await_count == 1 and "pinged_at" in state.last_alerts["G"]
    state.last_alerts.clear()


# ---------- /oao_find ----------
@pytest.mark.asyncio
async def test_find_queries_every_server_and_survives_errors():
    from cogs import find

    calls = []

    async def fake_get(url, params=None):
        calls.append((url, (params or {}).get("server")))
        if url == find.API_DINO_FEED:
            raise RuntimeError("down")
        if url == find.API_GET:
            return None
        return [None, "str", {"tp_name": "ABC", "zone_name": "abc", "rathole_name": "aBc"}]

    with patch("cogs.find.api_client") as api:
        api.get = fake_get
        found = await find.search_all("  AbC ")
    for url in (find.API_TP_CHECK, find.API_RATHOLES, find.API_SPAM_ZONES, find.API_DINO_FEED):
        assert {s for u, s in calls if u == url} == set(find.SERVERS)
    assert found["Generators"] == [] and found["Dino Feed"] == []
    assert len(found["TP Checks"]) == len(find.SERVERS)


def test_find_matches_case_insensitive_and_blank():
    from cogs.find import matches

    assert matches({"name": "Big CAVE"}, ("name",), "cave")
    assert not matches({"name": "x"}, ("name",), "   ")
    assert not matches({"name": None}, ("name",), "a")


def test_find_embed_caps():
    from cogs import find

    hits = [("2491", {"name": "n" * 150, "subzone": "z" * 50}) for _ in range(30)]
    e = find.build_find_embed("n", {"Generators": hits})
    f = e.fields[0]
    assert f.name == "Generators (30)" and len(f.value) <= 1024
    assert f.value.count("\n") <= find.MAX_PER_SECTION
    e2 = find.build_find_embed("n", {"Generators": hits[:3]})
    assert "and" not in e2.fields[0].value.split("\n")[-1][:6]


def test_find_embed_title_within_limit():
    from cogs import find

    assert len(find.build_find_embed("q" * 300, {"Generators": []}).title) <= 256


@pytest.mark.asyncio
async def test_oao_find_blank_query():
    from cogs.find import FindCog

    i = _interaction()
    with patch("cogs.find.search_all", new=AsyncMock()) as sa:
        await FindCog.oao_find.callback(FindCog(MagicMock()), i, "   ")
        sa.assert_not_awaited()
    i.response.defer.assert_awaited_once()
    assert "Type something" in i.followup.send.call_args.args[0]
