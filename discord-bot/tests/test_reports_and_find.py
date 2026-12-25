"""Global find picker, stale check, weekly planner, refuel leaderboard."""

import datetime as dt
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import pytest

from utils import now_utc


def _iso(days_ago):
    return (now_utc() - dt.timedelta(days=days_ago)).replace(tzinfo=None).isoformat(sep=" ")


def _i():
    return SimpleNamespace(
        response=SimpleNamespace(defer=AsyncMock(), send_modal=AsyncMock(), send_message=AsyncMock()),
        followup=SimpleNamespace(send=AsyncMock()),
    )


# ---------------------------------------------------------------- find picker
FOUND = {
    "Generators": [("2491", {"name": "[71] Gen Meat Lake", "server": "2491", "subzone": "North", "days": 5, "updated_at": None})],
    "TP Checks": [("2175", {"tp_name": "Meat TP", "zone": "South"})],
    "Ratholes": [("2513", {"rathole_name": "Meat Cave", "zone": "West"})],
    "Spam Zones": [("2491", {"zone_name": "Meat Field", "description": "d"})],
    "Dino Feed": [("2779", {"tp_name": "Meat Trough", "zone": "East"})],
}


def test_hit_options_show_type_server_and_zone():
    from cogs.find import HitView, flatten

    hits = flatten(FOUND)
    v = HitView(hits, [FOUND["Generators"][0][1]])
    opts = v.children[0].options
    assert [o.label for o in opts] == [
        "[Gen] [71] Gen Meat Lake", "[TP] Meat TP", "[Rathole] Meat Cave",
        "[Spam] Meat Field", "[Dino Feed] Meat Trough",
    ]
    assert opts[0].description == "Server 2491 · North"
    assert opts[1].description == "Server 2175 · South"


def test_hit_select_caps_at_25():
    from cogs.find import HitSelect

    hits = [("TP Checks", "2491", {"tp_name": f"t{i}"}) for i in range(40)]
    assert len(HitSelect(hits, []).options) == 25


@pytest.mark.asyncio
async def test_selecting_generator_opens_generator_actions():
    from cogs.find import HitSelect
    from cogs.generators import ActionView

    gens = [FOUND["Generators"][0][1]]
    s = HitSelect([("Generators", "2491", gens[0])], gens)
    s._values = ["0"]
    i = _i()
    await s.callback(i)
    i.response.defer.assert_awaited()
    args, kw = i.followup.send.call_args
    assert "5d 0h left" in args[0] and isinstance(kw["view"], ActionView)
    assert kw["view"].server == "2491"


@pytest.mark.asyncio
async def test_selecting_tp_opens_tp_view_at_that_tp():
    from cogs.find import open_hit
    from cogs.tp_check import TPCheckView

    rows = [{"tp_name": "Other"}, {"tp_name": "Meat TP", "zone": "South"}]
    i = _i()
    with patch("cogs.tp_check._fetch_tps", new=AsyncMock(return_value=rows)):
        await open_hit(i, "TP Checks", "2175", rows[1], [])
    kw = i.followup.send.call_args.kwargs
    assert isinstance(kw["view"], TPCheckView) and kw["view"].index == 1
    assert "Meat TP" in kw["embed"].title


@pytest.mark.asyncio
async def test_selecting_rathole_dino_spam_open_their_screens():
    from cogs.dinos import DinoFeedView
    from cogs.find import open_hit
    from cogs.ratholes import RatholeView
    from cogs.spam_zones import SpamView

    rows = [{"rathole_name": "A"}, {"rathole_name": "Meat Cave"}]
    i = _i()
    with patch("cogs.ratholes._fetch_ratholes", new=AsyncMock(return_value=rows)):
        await open_hit(i, "Ratholes", "2513", rows[1], [])
    v = i.followup.send.call_args.kwargs["view"]
    assert isinstance(v, RatholeView) and v.page == 1

    i = _i()
    await open_hit(i, "Dino Feed", "2779", FOUND["Dino Feed"][0][1], [])
    kw = i.followup.send.call_args.kwargs
    assert isinstance(kw["view"], DinoFeedView) and "Meat Trough" in kw["embed"].title

    i = _i()
    await open_hit(i, "Spam Zones", "2491", FOUND["Spam Zones"][0][1], [])
    assert isinstance(i.followup.send.call_args.kwargs["view"], SpamView)


@pytest.mark.asyncio
async def test_run_find_attaches_picker_only_when_hits():
    from cogs import find

    i = _i()
    with patch("cogs.find.search_all", new=AsyncMock(return_value=FOUND)):
        await find.run_find(i, "meat")
    assert isinstance(i.followup.send.call_args.kwargs["view"], find.HitView)
    i = _i()
    with patch("cogs.find.search_all", new=AsyncMock(return_value={"Generators": []})):
        await find.run_find(i, "zzz")
    assert "view" not in i.followup.send.call_args.kwargs


@pytest.mark.asyncio
async def test_home_screen_has_find_button_opening_modal():
    from cogs.dashboard import ServerSelectionView
    from cogs.find import FindButton, FindModal

    v = ServerSelectionView()
    btn = next(c for c in v.children if isinstance(c, FindButton))
    assert btn.custom_id == "oao:nav:find"
    i = _i()
    await btn.callback(i)
    assert isinstance(i.response.send_modal.call_args.args[0], FindModal)


# ---------------------------------------------------------------- stale
def test_find_stale_and_embed():
    from cogs.reports import build_stale_embed, find_stale

    data = [
        {"name": "Old", "server": "2491", "updated_at": _iso(45)},
        {"name": "Fresh", "server": "2491", "updated_at": _iso(2)},
        {"name": "Never", "server": "2175", "updated_at": None},
    ]
    stale = find_stale(data, 30)
    assert [g["name"] for g, _ in stale] == ["Never", "Old"]
    text = " ".join(f.value for f in build_stale_embed(stale).fields)
    assert "never updated" in text and "45d ago" in text and "Fresh" not in text
    assert "None" in build_stale_embed([]).description


# ---------------------------------------------------------------- planner
def test_planner_sorted_and_within_horizon():
    from cogs.reports import build_planner_embed, plan

    data = [
        {"name": "Later", "server": "2491", "days": 5, "updated_at": None},
        {"name": "Out", "server": "2491", "days": 0, "updated_at": None},
        {"name": "Soon", "server": "2175", "days": 1, "updated_at": None, "subzone": "North"},
        {"name": "Fine", "server": "2491", "days": 30, "updated_at": None},
    ]
    rows = plan(data, 7)
    assert [g["name"] for g, _ in rows] == ["Out", "Soon", "Later"]
    e = build_planner_embed(rows)
    body = e.fields[0].value
    assert body.index("Out") < body.index("Soon") < body.index("Later")
    assert "OUT NOW" in body and "<t:" in body and "North" in body
    assert "1 already out" in e.description
    assert "Nothing runs out" in build_planner_embed([]).description


def test_planner_fields_stay_within_limits():
    from cogs.reports import build_planner_embed, plan

    data = [{"name": f"Generator {i:03d} long name", "server": "2491", "days": i / 100, "updated_at": None}
            for i in range(400)]
    e = build_planner_embed(plan(data, 7))
    assert len(e.fields) <= 25 and all(len(f.value) <= 1024 for f in e.fields)


# ---------------------------------------------------------------- leaderboard
def test_count_refuels_parses_log_lines():
    from cogs.reports import count_refuels

    c = count_refuels([
        "[log] bob -> UPDATE -> Gen A [2491] -> 30.0d",
        "[log] bob -> UPDATE -> Gen B [2491] -> 10.0d",
        "[log] amy -> UPDATE -> Gen C [2175] -> 5.0d",
        "[log] amy -> DELETE -> Gen C [2175]",
        "random chat",
    ])
    assert c == {"bob": 2, "amy": 1}


@pytest.mark.asyncio
async def test_read_refuel_log_only_counts_bot_messages():
    from cogs import reports

    me = SimpleNamespace(id=1)
    msgs = [SimpleNamespace(author=me, content="[log] bob -> UPDATE -> G [1] -> 1d"),
            SimpleNamespace(author=SimpleNamespace(id=2), content="[log] fake -> UPDATE -> G [1] -> 1d")]

    async def history(**_k):
        for m in msgs:
            yield m

    ch = MagicMock(spec=discord.TextChannel)
    ch.history = history
    bot = MagicMock()
    bot.user = me
    bot.get_channel.return_value = ch
    assert await reports.read_refuel_log(bot) == {"bob": 1}
    bot.get_channel.return_value = None
    assert await reports.read_refuel_log(bot) is None


def test_leaderboard_embed_states():
    from collections import Counter

    from cogs.reports import build_leaderboard_embed

    assert "LOG_CHANNEL_ID" in build_leaderboard_embed(None).description
    assert "No refuels" in build_leaderboard_embed(Counter()).description
    e = build_leaderboard_embed(Counter({"bob": 3, "amy": 5}))
    assert e.description.index("amy") < e.description.index("bob")
    assert "8 refuels" in e.footer.text


@pytest.mark.asyncio
async def test_weekly_post_only_on_configured_weekday():
    from cogs import reports

    ch = MagicMock(spec=discord.TextChannel)
    ch.send = AsyncMock()
    bot = MagicMock()
    bot.get_channel.return_value = ch
    cog = reports.ReportsCog.__new__(reports.ReportsCog)
    cog.bot = bot
    today = now_utc().weekday()
    with patch.object(reports, "_generators", new=AsyncMock(return_value=[])), \
            patch.object(reports, "read_refuel_log", new=AsyncMock(return_value=None)), \
            patch.object(reports, "weekly_channel_id", return_value=5):
        with patch.object(reports, "WEEKLY_POST_WEEKDAY", (today + 1) % 7):
            await reports.ReportsCog.weekly_post.coro(cog)
        ch.send.assert_not_awaited()
        with patch.object(reports, "WEEKLY_POST_WEEKDAY", today):
            await reports.ReportsCog.weekly_post.coro(cog)
    assert len(ch.send.call_args.kwargs["embeds"]) == 2


def test_tools_tab_has_stale_button():
    from cogs.generators import MainView, StaleButton

    v = MainView([], 0, "tools")
    assert any(isinstance(c, StaleButton) for c in v.children)
    v.to_components()


# ---------------------------------------------------------------- planner picker + shoutout
def test_planner_pick_options_and_persistence():
    from cogs.reports import PlannerPick, PlannerView, _planner_kwargs

    rows = [({"name": "Out", "server": "2491"}, 0), ({"name": "Soon", "server": "2175"}, 1.5),
            ({"name": "Out", "server": "2491"}, 0)]
    p = PlannerPick(rows)
    assert [o.value for o in p.options] == ["Out", "Soon"]
    assert p.options[0].description == "Server 2491 - OUT NOW"
    assert "1d 12h left" in p.options[1].description
    assert p.custom_id == "oao:planner:pick"
    assert PlannerView().is_persistent()
    assert _planner_kwargs([]) == {}
    assert len(PlannerPick([({"name": f"g{i}", "server": "1"}, 1) for i in range(40)]).options) == 25


@pytest.mark.asyncio
async def test_planner_pick_opens_refuel_actions_with_fresh_data():
    from cogs import reports
    from cogs.generators import ActionView

    p = reports.PlannerPick()
    p._values = ["Gen A"]
    i = _i()
    data = [{"name": "Gen A", "server": "2491", "days": 2, "updated_at": None}]
    with patch.object(reports, "_generators", new=AsyncMock(return_value=data)):
        await p.callback(i)
    args, kw = i.followup.send.call_args
    assert "2d 0h left" in args[0] and isinstance(kw["view"], ActionView)

    p._values = ["Deleted Gen"]
    i = _i()
    with patch.object(reports, "_generators", new=AsyncMock(return_value=data)):
        await p.callback(i)
    assert "couldn't be found" in i.followup.send.call_args.args[0]


def test_shoutout_tags_winner_and_handles_ties():
    from collections import Counter

    from cogs.reports import refuel_user_ids, shoutout_text

    lines = ["[log] bob -> UPDATE -> G [1] -> 1.0d (id:111)", "[log] amy -> UPDATE -> G [1] -> 1.0d"]
    ids = refuel_user_ids(lines)
    assert ids == {"bob": 111}
    assert "<@111>" in shoutout_text(Counter({"bob": 5, "amy": 2}), ids)
    tie = shoutout_text(Counter({"bob": 3, "amy": 3}), ids)
    assert "**amy** and <@111>" in tie and "Top refuellers" in tie
    assert shoutout_text(Counter(), {}) is None


@pytest.mark.asyncio
async def test_log_line_carries_user_id_and_still_parses():
    from cogs.logging_cog import LoggingCog
    from cogs.reports import count_refuels, refuel_user_ids

    ch = MagicMock(spec=discord.TextChannel)
    ch.send = AsyncMock()
    bot = MagicMock()
    bot.get_channel.return_value = ch
    cog = LoggingCog(bot)
    class _User:
        id = 42

        def __str__(self):
            return "zed"

    user = _User()
    await cog.log_action(user, "UPDATE", "Gen A", "2491", "30.0d")
    line = ch.send.call_args.args[0]
    assert line.endswith("(id:42)")
    assert count_refuels([line]) == {"zed": 1} and refuel_user_ids([line]) == {"zed": 42}


@pytest.mark.asyncio
async def test_weekly_post_attaches_picker_and_sends_shoutout():
    from cogs import reports

    ch = MagicMock(spec=discord.TextChannel)
    ch.send = AsyncMock()
    bot = MagicMock()
    bot.get_channel.return_value = ch
    cog = reports.ReportsCog.__new__(reports.ReportsCog)
    cog.bot = bot
    data = [{"name": "Gen A", "server": "2491", "days": 1, "updated_at": None}]
    texts = ["[log] bob -> UPDATE -> Gen A [2491] -> 1.0d (id:7)"]
    with patch.object(reports, "_generators", new=AsyncMock(return_value=data)), \
            patch.object(reports, "_log_texts", new=AsyncMock(return_value=texts)), \
            patch.object(reports, "weekly_channel_id", return_value=5), \
            patch.object(reports, "WEEKLY_POST_WEEKDAY", now_utc().weekday()):
        await reports.ReportsCog.weekly_post.coro(cog)
    first, second = ch.send.call_args_list
    assert isinstance(first.kwargs["view"], reports.PlannerView)
    assert "<@7>" in second.args[0]
    assert second.kwargs["allowed_mentions"].users is True


@pytest.mark.asyncio
async def test_home_screen_planner_button():
    from cogs import reports
    from cogs.dashboard import ServerSelectionView

    v = ServerSelectionView()
    assert v.is_persistent()
    v.to_components()
    btn = next(c for c in v.children if isinstance(c, reports.PlannerButton))
    assert btn.custom_id == "oao:nav:planner"
    i = _i()
    data = [{"name": "Gen A", "server": "2491", "days": 1, "updated_at": None}]
    with patch.object(reports, "_generators", new=AsyncMock(return_value=data)):
        await btn.callback(i)
    i.response.defer.assert_awaited()
    kw = i.followup.send.call_args.kwargs
    assert kw["ephemeral"] is True and isinstance(kw["view"], reports.PlannerView)
    assert "Refuel planner" in kw["embed"].title


@pytest.mark.asyncio
async def test_server_menu_planner_shows_only_that_server():
    from cogs import reports
    from cogs.dashboard import ServerMenuView

    with patch("cogs.zones.warm"):
        v = ServerMenuView("2491")
    v.to_components()
    assert v.is_persistent()
    btn = next(c for c in v.children if isinstance(c, reports.PlannerButton))
    assert btn.custom_id == "oao:menu:planner:2491"
    data = [{"name": "Mine", "server": "2491", "days": 1, "updated_at": None},
            {"name": "Theirs", "server": "2175", "days": 1, "updated_at": None}]
    i = _i()
    with patch.object(reports, "_generators", new=AsyncMock(return_value=data)):
        await btn.callback(i)
    kw = i.followup.send.call_args.kwargs
    text = " ".join(f.value for f in kw["embed"].fields)
    assert "Mine" in text and "Theirs" not in text and "Server 2491" in kw["embed"].title
    assert [o.value for o in kw["view"].children[0].options] == ["Mine"]


@pytest.mark.asyncio
async def test_home_screen_leaderboard_button():
    from collections import Counter

    from cogs import reports
    from cogs.dashboard import ServerSelectionView

    v = ServerSelectionView()
    v.to_components()
    btn = next(c for c in v.children if isinstance(c, reports.LeaderboardButton))
    assert btn.custom_id == "oao:nav:leaderboard"
    i = _i()
    i.client = MagicMock()
    with patch.object(reports, "read_refuel_log", new=AsyncMock(return_value=Counter({"bob": 2}))):
        await btn.callback(i)
    kw = i.followup.send.call_args.kwargs
    assert kw["ephemeral"] is True and "bob" in kw["embed"].description


def test_count_refuels_per_server_handles_brackets_in_names():
    from cogs.reports import count_refuels

    lines = [
        "[log] bob -> UPDATE -> [71] Gen Meat Lake [2491] -> 30.0d (id:1)",
        "[log] bob -> UPDATE -> [12] Gen X [2175] -> 5.0d",
        "[log] amy -> UPDATE -> Gen Y [2491] -> 5.0d",
        "[log] amy -> UPDATE -> Gen Z [Unknown] -> 5.0d",
    ]
    assert count_refuels(lines, "2491") == {"bob": 1, "amy": 1}
    assert count_refuels(lines, "2175") == {"bob": 1}
    assert count_refuels(lines) == {"bob": 2, "amy": 2}


@pytest.mark.asyncio
async def test_server_menu_leaderboard_button():
    from cogs import reports
    from cogs.dashboard import ServerMenuView

    with patch("cogs.zones.warm"):
        v = ServerMenuView("2491")
    v.to_components()
    btn = next(c for c in v.children if isinstance(c, reports.LeaderboardButton))
    assert btn.custom_id == "oao:menu:leaderboard:2491"
    texts = ["[log] bob -> UPDATE -> G1 [2491] -> 1.0d", "[log] amy -> UPDATE -> G2 [2175] -> 1.0d"]
    i = _i()
    i.client = MagicMock()
    with patch.object(reports, "_log_texts", new=AsyncMock(return_value=texts)):
        await btn.callback(i)
    e = i.followup.send.call_args.kwargs["embed"]
    assert "Server 2491" in e.title and "bob" in e.description and "amy" not in e.description
