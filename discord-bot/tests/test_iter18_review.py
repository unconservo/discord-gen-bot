"""Iteration 18 review: gaps in find picker + reports (Discord limits, error paths, config)."""

import datetime as dt
import importlib
from collections import Counter
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import pytest

from utils import now_utc


def _i():
    return SimpleNamespace(
        response=SimpleNamespace(defer=AsyncMock(), send_modal=AsyncMock(), send_message=AsyncMock()),
        followup=SimpleNamespace(send=AsyncMock()),
    )


def _iso(days_ago):
    return (now_utc() - dt.timedelta(days=days_ago)).replace(tzinfo=None).isoformat(sep=" ")


# ---------------------------------------------------------------- imports / circularity
def test_find_and_reports_import_cleanly_in_isolation():
    import sys

    for m in ("cogs.find", "cogs.reports"):
        sys.modules.pop(m, None)
        importlib.import_module(m)


# ---------------------------------------------------------------- search_all
@pytest.mark.asyncio
async def test_search_all_queries_every_server_and_matches_partial_case_insensitive():
    from cogs import find
    from config import API_GET, SERVERS

    calls = []

    async def fake_get(url, params=None):
        calls.append((url, dict(params or {})))
        if url == API_GET:
            return [{"name": "Gen MEAT", "server": SERVERS[0]}, {"name": "x", "subzone": "meatzone", "server": SERVERS[0]},
                    {"name": "nope"}, "junk"]
        return [{"tp_name": "Meaty TP", "rathole_name": "meat hole", "zone_name": "MeatSpam", "zone": "z"}]

    with patch.object(find.api_client, "get", side_effect=fake_get):
        out = await find.search_all("meat")
    assert len(out["Generators"]) == 2
    assert len(calls) == 1 + len(find.SOURCES) * len(SERVERS)
    for section in find.SOURCES:
        assert len(out[section]) == len(SERVERS)
    assert {s for s, _ in out["TP Checks"]} == set(SERVERS)


@pytest.mark.asyncio
async def test_search_all_survives_api_errors():
    from cogs import find

    with patch.object(find.api_client, "get", side_effect=RuntimeError("down")):
        out = await find.search_all("meat")
    assert sum(len(v) for v in out.values()) == 0


# ---------------------------------------------------------------- picker option limits
def test_hit_option_truncates_to_discord_limits():
    from cogs.find import hit_option

    o = hit_option(0, "TP Checks", "2491", {"tp_name": "x" * 300, "zone": "z" * 300})
    assert len(o.label) <= 100 and len(o.description) <= 100
    o = hit_option(1, "Spam Zones", "2491", {"zone_name": "", "description": "d"})
    assert o.label == "[Spam] ?" and o.description == "Server 2491"


def test_hit_view_with_25_plus_hits_renders():
    from cogs.find import HitView

    hits = [("TP Checks", "2491", {"tp_name": f"t{i}"}) for i in range(60)]
    v = HitView(hits, [])
    comps = v.to_components()
    assert len(comps[0]["components"][0]["options"]) == 25
    assert len({o.value for o in v.children[0].options}) == 25


def test_find_embed_total_length_within_6000():
    from cogs.find import build_find_embed

    found = {s: [("2491", {"name": "n" * 90, "tp_name": "n" * 90, "rathole_name": "n" * 90,
                           "zone_name": "n" * 90, "zone": "z" * 60, "subzone": "z" * 60})] * 40
             for s in ("Generators", "TP Checks", "Ratholes", "Spam Zones", "Dino Feed")}
    e = build_find_embed("q" * 100, found)
    e.set_footer(text="Dropdown shows the first 25 - type more of the name to narrow it down.")
    assert len(e) <= 6000


# ---------------------------------------------------------------- open_hit edge cases
@pytest.mark.asyncio
async def test_open_tp_hit_when_tp_deleted_says_so():
    from cogs.find import open_hit

    i = _i()
    with patch("cogs.tp_check._fetch_tps", new=AsyncMock(return_value=[])):
        await open_hit(i, "TP Checks", "2175", {"tp_name": "Gone"}, [])
    assert "may have been deleted" in i.followup.send.call_args.args[0]


@pytest.mark.asyncio
async def test_open_rathole_hit_with_empty_list_still_responds():
    from cogs.find import open_hit

    i = _i()
    with patch("cogs.ratholes._fetch_ratholes", new=AsyncMock(return_value=[])):
        await open_hit(i, "Ratholes", "2513", {"rathole_name": "Gone"}, [])
    i.followup.send.assert_awaited_once()


@pytest.mark.asyncio
async def test_hit_select_responds_exactly_once_per_route():
    from cogs.find import HitSelect

    gens = [{"name": "G", "server": "2491", "days": 3, "updated_at": None}]
    hits = [("Generators", "2491", gens[0]), ("TP Checks", "2175", {"tp_name": "T"}),
            ("Ratholes", "2513", {"rathole_name": "R"}), ("Spam Zones", "2491", {"zone_name": "S"}),
            ("Dino Feed", "2779", {"tp_name": "D"})]
    with patch("cogs.tp_check._fetch_tps", new=AsyncMock(return_value=[{"tp_name": "T"}])), \
            patch("cogs.ratholes._fetch_ratholes", new=AsyncMock(return_value=[{"rathole_name": "R"}])):
        for idx in range(len(hits)):
            s = HitSelect(hits, gens)
            s._values = [str(idx)]
            i = _i()
            await s.callback(i)
            assert i.response.defer.await_count == 1
            assert i.followup.send.await_count == 1
            assert i.response.send_message.await_count == 0


@pytest.mark.asyncio
async def test_hit_select_api_failure_still_answers_user():
    """GAP: if the fresh TP fetch raises after defer(thinking=True), the user is left on 'thinking...'."""
    from cogs.find import HitSelect

    s = HitSelect([("TP Checks", "2175", {"tp_name": "T"})], [])
    s._values = ["0"]
    i = _i()
    with patch("cogs.tp_check._fetch_tps", new=AsyncMock(side_effect=RuntimeError("api down"))):
        try:
            await s.callback(i)
        except RuntimeError:
            pass
    assert i.followup.send.await_count == 1, "no followup sent - deferred 'thinking' message hangs"


@pytest.mark.asyncio
async def test_run_find_blank_query_and_slash_command_defers_once():
    from cogs import find

    i = _i()
    await find.run_find(i, "   ")
    assert "Type something" in i.followup.send.call_args.args[0]

    cog = find.FindCog(MagicMock())
    i = _i()
    with patch("cogs.find.search_all", new=AsyncMock(return_value={"Generators": []})):
        await find.FindCog.oao_find.callback(cog, i, "zzz")
    assert i.response.defer.await_count == 1 and i.followup.send.await_count == 1


@pytest.mark.asyncio
async def test_find_modal_submit_defers_then_runs():
    from cogs import find

    m = find.FindModal()
    m.query._value = "meat"
    i = _i()
    with patch("cogs.find.run_find", new=AsyncMock()) as rf:
        await m.on_submit(i)
    i.response.defer.assert_awaited_once()
    assert rf.call_args.args[1] == "meat"


def test_server_selection_view_within_component_limits():
    from cogs.dashboard import ServerSelectionView

    v = ServerSelectionView()
    rows = v.to_components()
    assert len(rows) <= 5 and all(len(r["components"]) <= 5 for r in rows)
    ids = [c.custom_id for c in v.children]
    assert len(ids) == len(set(ids))


# ---------------------------------------------------------------- reports: Discord embed limits
def test_stale_embed_total_length_within_6000():
    """GAP: 25 fields x 1024 chars can exceed Discord's 6000-char per-embed total."""
    from cogs.reports import build_stale_embed, find_stale

    data = [{"name": f"[{i}] Generator Long Name Here", "server": "2491", "updated_at": None} for i in range(300)]
    e = build_stale_embed(find_stale(data, 30))
    assert len(e.fields) <= 25 and all(0 < len(f.value) <= 1024 for f in e.fields)
    assert len(e) <= 6000, f"stale embed is {len(e)} chars (>6000 -> Discord 400)"


def test_planner_embed_total_length_within_6000():
    from cogs.reports import build_planner_embed, plan

    data = [{"name": f"[{i}] Generator Long Name Here", "server": "2491", "days": i / 50,
             "updated_at": None, "subzone": "North Ridge"} for i in range(300)]
    e = build_planner_embed(plan(data, 7))
    assert len(e) <= 6000, f"planner embed is {len(e)} chars (>6000 -> Discord 400)"


def test_weekly_post_embeds_combined_within_6000():
    from cogs.reports import build_leaderboard_embed, build_planner_embed, plan

    data = [{"name": f"[{i}] Gen", "server": "2491", "days": i / 20, "updated_at": None} for i in range(120)]
    embeds = [build_planner_embed(plan(data, 7)),
              build_leaderboard_embed(Counter({f"user{i}": i for i in range(1, 20)}))]
    assert sum(len(e) for e in embeds) <= 6000, "message embeds combined exceed 6000 chars"


# ---------------------------------------------------------------- reports: logic
def test_find_stale_boundary_and_bad_timestamps():
    from cogs.reports import find_stale

    data = [{"name": "Edge", "updated_at": _iso(30.01)}, {"name": "Young", "updated_at": _iso(29.9)},
            {"name": "Junk", "updated_at": "not-a-date"}, {"name": "Missing"}]
    names = [g["name"] for g, _ in find_stale(data, 30)]
    assert "Edge" in names and "Young" not in names and "Junk" in names and "Missing" in names


def test_plan_ignores_bad_days_and_uses_effective_days():
    from cogs.reports import plan

    data = [{"name": "Bad", "days": "abc"}, {"name": "NoDays"},
            {"name": "Decayed", "days": 10, "updated_at": _iso(5)},  # ~5d left -> in
            {"name": "Full", "days": 10, "updated_at": _iso(0)}]
    names = [g["name"] for g, _ in plan(data, 7)]
    assert names == ["Decayed"]


def test_count_refuels_matches_logging_cog_format():
    from cogs.reports import count_refuels

    user = "bob"
    line = f"[log] {user} -> UPDATE -> {'[71] Gen A'} [{'2491'}] -> {30.0:.1f}d"
    assert count_refuels([line, "[log] bob -> ADD -> X [2491] -> 1.0d", None, ""]) == {"bob": 1}


@pytest.mark.asyncio
async def test_read_refuel_log_passes_7_day_window():
    from cogs import reports

    seen = {}

    async def history(**k):
        seen.update(k)
        if False:
            yield

    ch = MagicMock(spec=discord.TextChannel)
    ch.history = history
    bot = MagicMock()
    bot.user = SimpleNamespace(id=1)
    bot.get_channel.return_value = ch
    assert await reports.read_refuel_log(bot) == Counter()
    age = now_utc() - seen["after"]
    assert dt.timedelta(days=6.99) < age < dt.timedelta(days=7.01) and seen["limit"] is None


@pytest.mark.asyncio
async def test_leaderboard_command_forbidden_history_still_answers():
    """GAP: Forbidden from channel.history after defer -> no followup, user sees 'thinking' forever."""
    from cogs import reports

    async def history(**_k):
        raise discord.Forbidden(MagicMock(status=403, reason="x"), "Missing Access")
        yield  # noqa

    ch = MagicMock(spec=discord.TextChannel)
    ch.history = history
    bot = MagicMock()
    bot.user = SimpleNamespace(id=1)
    bot.get_channel.return_value = ch
    cog = reports.ReportsCog.__new__(reports.ReportsCog)
    cog.bot = bot
    i = _i()
    try:
        await reports.ReportsCog.oao_leaderboard.callback(cog, i)
    except discord.Forbidden:
        pass
    assert i.followup.send.await_count == 1


@pytest.mark.asyncio
async def test_stale_and_planner_commands_respond_once():
    from cogs import reports

    cog = reports.ReportsCog.__new__(reports.ReportsCog)
    cog.bot = MagicMock()
    data = [{"name": "A", "server": "2491", "days": 1, "updated_at": None}]
    with patch.object(reports, "_generators", new=AsyncMock(return_value=data)):
        i = _i()
        await reports.ReportsCog.oao_stale.callback(cog, i)
        assert i.response.defer.call_args.kwargs.get("ephemeral") is True
        assert i.followup.send.call_args.kwargs.get("ephemeral") is True
        i = _i()
        await reports.ReportsCog.oao_planner.callback(cog, i)
        assert i.followup.send.await_count == 1
        assert "A" in i.followup.send.call_args.kwargs["embed"].fields[0].value


@pytest.mark.asyncio
async def test_weekly_post_no_channel_and_send_error_dont_raise():
    from cogs import reports

    cog = reports.ReportsCog.__new__(reports.ReportsCog)
    cog.bot = MagicMock()
    cog.bot.get_channel.return_value = None
    with patch.object(reports, "WEEKLY_POST_WEEKDAY", now_utc().weekday()):
        await reports.ReportsCog.weekly_post.coro(cog)
        ch = MagicMock(spec=discord.TextChannel)
        ch.send = AsyncMock(side_effect=RuntimeError("boom"))
        cog.bot.get_channel.return_value = ch
        with patch.object(reports, "_generators", new=AsyncMock(return_value=[])), \
                patch.object(reports, "read_refuel_log", new=AsyncMock(return_value=None)):
            await reports.ReportsCog.weekly_post.coro(cog)


def test_weekly_channel_fallback_chain():
    from cogs import reports

    with patch.multiple(reports, WEEKLY_CHANNEL_ID=0, STATS_CHANNEL_ID=0, ALERT_CHANNEL_ID=7, LOG_CHANNEL_ID=9):
        assert reports.weekly_channel_id() == 7
    with patch.multiple(reports, WEEKLY_CHANNEL_ID=0, STATS_CHANNEL_ID=3, ALERT_CHANNEL_ID=7, LOG_CHANNEL_ID=9):
        assert reports.weekly_channel_id() == 3
    with patch.multiple(reports, WEEKLY_CHANNEL_ID=1, STATS_CHANNEL_ID=3, ALERT_CHANNEL_ID=7, LOG_CHANNEL_ID=9):
        assert reports.weekly_channel_id() == 1


# ---------------------------------------------------------------- config
def _reload_config(monkeypatch, **env):
    import config

    for k, v in env.items():
        monkeypatch.setenv(k, v)
    return importlib.reload(config)


def test_config_planner_stale_env_float(monkeypatch):
    c = _reload_config(monkeypatch, PLANNER_DAYS="10.5", STALE_DAYS="junk")
    try:
        assert c.PLANNER_DAYS == 10.5 and c.STALE_DAYS == 30.0
    finally:
        monkeypatch.delenv("PLANNER_DAYS")
        monkeypatch.delenv("STALE_DAYS")
        importlib.reload(c)


def test_config_weekly_ids(monkeypatch):
    c = _reload_config(monkeypatch, WEEKLY_CHANNEL_ID="<#123>", WEEKLY_POST_WEEKDAY="6", WEEKLY_POST_HOUR_UTC="18")
    try:
        assert c.WEEKLY_CHANNEL_ID == 123 and c.WEEKLY_POST_WEEKDAY == 6 and c.WEEKLY_POST_HOUR_UTC == 18
    finally:
        for k in ("WEEKLY_CHANNEL_ID", "WEEKLY_POST_WEEKDAY", "WEEKLY_POST_HOUR_UTC"):
            monkeypatch.delenv(k)
        importlib.reload(c)


def test_config_weekly_hour_zero_is_midnight(monkeypatch):
    """GAP: WEEKLY_POST_HOUR_UTC=0 is turned into 12 by `or 12`."""
    c = _reload_config(monkeypatch, WEEKLY_POST_HOUR_UTC="0")
    try:
        assert c.WEEKLY_POST_HOUR_UTC == 0
    finally:
        monkeypatch.delenv("WEEKLY_POST_HOUR_UTC")
        importlib.reload(c)


# ---------------------------------------------------------------- generators tools tab
def test_tools_tab_stale_button_renders_and_responds_once():
    from cogs.generators import MainView, StaleButton

    v = MainView([], 0, "tools")
    rows = v.to_components()
    assert len(rows) <= 5 and all(len(r["components"]) <= 5 for r in rows)
    assert sum(1 for c in v.children if isinstance(c, StaleButton)) == 1


@pytest.mark.asyncio
async def test_stale_button_callback():
    from cogs import reports
    from cogs.generators import StaleButton

    b = StaleButton()
    i = _i()
    with patch.object(reports, "_generators", new=AsyncMock(return_value=[{"name": "Old", "server": "1", "updated_at": None}])):
        await b.callback(i)
    i.response.defer.assert_awaited_once()
    assert "Old" in i.followup.send.call_args.kwargs["embed"].fields[0].value
