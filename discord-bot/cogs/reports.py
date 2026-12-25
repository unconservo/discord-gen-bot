"""Reports: stale generators, weekly refuel planner, refuel leaderboard."""

from __future__ import annotations

import datetime as dt
import logging
import re
from collections import Counter
from typing import Dict, List, Optional, Tuple

import discord
from discord import app_commands
from discord.ext import commands, tasks

from api_client import api_client
from config import (
    ALERT_CHANNEL_ID,
    API_GET,
    LOG_CHANNEL_ID,
    PLANNER_DAYS,
    STALE_DAYS,
    STATS_CHANNEL_ID,
    WEEKLY_CHANNEL_ID,
    WEEKLY_POST_HOUR_UTC,
    WEEKLY_POST_WEEKDAY,
)
from utils import effective_days, format_time, now_utc, parse_iso_utc

log = logging.getLogger(__name__)

_REFUEL_RE = re.compile(r"^\[log\] (.+?) -> UPDATE -> ")
_SERVER_RE = re.compile(r"^\[log\] .+? -> UPDATE -> .* \[([^\]]*)\](?: ->| \(id:|\s*$)")
_UID_RE = re.compile(r"\(id:(\d+)\)\s*$")
_WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


async def _generators() -> List[dict]:
    data = await api_client.get(API_GET)
    return [g for g in data if isinstance(g, dict) and g.get("name")] if isinstance(data, list) else []


def _remaining(g: dict) -> Optional[float]:
    try:
        return effective_days(float(g["days"]), g.get("updated_at"))
    except (KeyError, TypeError, ValueError):
        return None


EMBED_BUDGET = 2900  # weekly post sends 2 embeds in one message (6000 total)


def _add_lines(embed: discord.Embed, lines: List[str], title: str, budget: int = EMBED_BUDGET) -> None:
    """Pack lines into <=1024-char fields, keeping the whole embed under `budget`."""
    chunk, part = "", 1
    for n, line in enumerate(lines):
        line = line[:1000]
        if len(embed) + len(chunk) + len(line) + 60 > budget or len(embed.fields) >= 23:
            if chunk:
                embed.add_field(name=f"{title} ({part})", value=chunk, inline=False)
            embed.add_field(name="...", value=f"and {len(lines) - n} more", inline=False)
            return
        if len(chunk) + len(line) + 1 > 1024:
            embed.add_field(name=f"{title} ({part})", value=chunk, inline=False)
            chunk, part = "", part + 1
        chunk = f"{chunk}\n{line}" if chunk else line
    if chunk:
        embed.add_field(name=title if part == 1 else f"{title} ({part})", value=chunk, inline=False)


# ------------------------------------------------------------------ stale
def find_stale(data: List[dict], days: float = STALE_DAYS) -> List[Tuple[dict, Optional[float]]]:
    """Generators not refuelled in the bot for `days`+ (None age = never recorded)."""
    now = now_utc()
    out: List[Tuple[dict, Optional[float]]] = []
    for g in data:
        ts = parse_iso_utc(g.get("updated_at") or "")
        age = (now - ts).total_seconds() / 86400 if ts else None
        if age is None or age >= days:
            out.append((g, age))
    out.sort(key=lambda x: -(x[1] if x[1] is not None else 10**9))
    return out


def build_stale_embed(stale: List[Tuple[dict, Optional[float]]], days: float = STALE_DAYS) -> discord.Embed:
    embed = discord.Embed(
        title=f"Generators not refuelled in the bot for {days:g}+ days",
        color=0xE67E22 if stale else 0x2ECC71,
    )
    if not stale:
        embed.description = "None - every generator has been updated recently."
        return embed
    embed.description = (
        f"{len(stale)} generator(s). Their fuel times are probably out of date - "
        "press **Refuel** on each and enter the real days left."
    )
    lines = [
        f"`{g.get('server', '?')}` **{g['name']}** - "
        + (f"last update {int(age)}d ago" if age is not None else "never updated")
        for g, age in stale
    ]
    _add_lines(embed, lines, "Generators")
    return embed


# ------------------------------------------------------------------ planner
def plan(
    data: List[dict], horizon: float = PLANNER_DAYS, server: Optional[str] = None
) -> List[Tuple[dict, float]]:
    if server:
        data = [g for g in data if str(g.get("server")) == str(server)]
    rows = [(g, r) for g in data if (r := _remaining(g)) is not None and r <= horizon]
    rows.sort(key=lambda x: x[1])
    return rows


def build_planner_embed(
    rows: List[Tuple[dict, float]], horizon: float = PLANNER_DAYS, server: Optional[str] = None
) -> discord.Embed:
    where = f" - Server {server}" if server else ""
    embed = discord.Embed(
        title=f"Refuel planner{where} - next {horizon:g} days",
        color=0xE74C3C if rows else 0x2ECC71,
    )
    if not rows:
        embed.description = f"Nothing runs out in the next {horizon:g} days."
        return embed
    now = now_utc()
    out_now = sum(1 for _, r in rows if r <= 0)
    embed.description = f"{len(rows)} generator(s) to refuel" + (
        f" - **{out_now} already out**" if out_now else ""
    )
    lines = []
    for g, r in rows:
        zone = f" · {g['subzone']}" if g.get("subzone") else ""
        when = "**OUT NOW**" if r <= 0 else f"<t:{int((now + dt.timedelta(days=r)).timestamp())}:f> ({format_time(r)})"
        lines.append(f"{when} - `{g.get('server', '?')}` {g['name']}{zone}")
    _add_lines(embed, lines, "Runs out")
    return embed


# ------------------------------------------------------------------ leaderboard
def count_refuels(messages: List[str], server: Optional[str] = None) -> Counter:
    counts: Counter = Counter()
    for text in messages:
        m = _REFUEL_RE.match(text or "")
        if not m:
            continue
        if server:
            s = _SERVER_RE.match(text)
            if not s or s.group(1) != str(server):
                continue
        counts[m.group(1)] += 1
    return counts


def refuel_user_ids(messages: List[str]) -> Dict[str, int]:
    """username -> Discord user id, from log lines that carry '(id:123)'."""
    out: Dict[str, int] = {}
    for text in messages:
        m, u = _REFUEL_RE.match(text or ""), _UID_RE.search(text or "")
        if m and u:
            out[m.group(1)] = int(u.group(1))
    return out


async def read_refuel_log(
    bot: commands.Bot, days: int = 7, server: Optional[str] = None
) -> Optional[Counter]:
    texts = await _log_texts(bot, days)
    return None if texts is None else count_refuels(texts, server)


async def _log_texts(bot: commands.Bot, days: int = 7) -> Optional[List[str]]:
    """The bot's own lines from the log channel for the last `days` days."""
    ch = bot.get_channel(LOG_CHANNEL_ID)
    if not isinstance(ch, discord.TextChannel):
        return None
    after = now_utc() - dt.timedelta(days=days)
    try:
        texts = [
            m.content
            async for m in ch.history(limit=None, after=after)
            if bot.user and m.author.id == bot.user.id
        ]
    except discord.HTTPException as e:  # Forbidden = no Read Message History
        log.warning("Can't read log channel history: %s", e)
        return None
    return texts


def shoutout_text(counts: Counter, ids: Dict[str, int]) -> Optional[str]:
    """Congratulate the top refueller(s); tag them when their id is known."""
    if not counts:
        return None
    best = max(counts.values())
    winners = sorted(u for u, n in counts.items() if n == best)
    names = [f"<@{ids[u]}>" if u in ids else f"**{u}**" for u in winners]
    who = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
    title = "Top refueller" if len(names) == 1 else "Top refuellers"
    return (
        f"Congratulations {who}! {title} of the week with **{best}** refuel(s). "
        "Thanks for keeping the generators running!"
    )


def build_leaderboard_embed(
    counts: Optional[Counter], days: int = 7, server: Optional[str] = None
) -> discord.Embed:
    where = f" - Server {server}" if server else ""
    embed = discord.Embed(title=f"Refuel leaderboard{where} - last {days} days", color=0xF1C40F)
    if counts is None:
        embed.description = (
            "Can't read the log channel. Set LOG_CHANNEL_ID in Railway Variables and give "
            "the bot *Read Message History* there."
        )
    elif not counts:
        embed.description = "No refuels recorded this week."
    else:
        medals = ["1.", "2.", "3."]
        embed.description = "\n".join(
            f"{medals[i] if i < 3 else f'{i + 1}.'} **{user}** - {n} refuel(s)"
            for i, (user, n) in enumerate(counts.most_common(15))
        )
        embed.set_footer(text=f"{sum(counts.values())} refuels in total")
    return embed


class PlannerPick(discord.ui.Select):
    """Persistent dropdown on planner posts: pick a generator -> its Refuel options."""

    def __init__(self, rows: Optional[List[Tuple[dict, float]]] = None) -> None:
        options, seen = [], set()
        for g, r in rows or []:
            name = str(g.get("name", ""))[:100]
            if not name or name in seen:
                continue
            seen.add(name)
            desc = f"Server {g.get('server', '?')} - " + ("OUT NOW" if r <= 0 else f"{format_time(r)} left")
            options.append(discord.SelectOption(label=name, value=name, description=desc[:100]))
            if len(options) == 25:
                break
        super().__init__(
            placeholder="Refuel a generator from this list...",
            options=options or [discord.SelectOption(label="-", value="__none__")],
            custom_id="oao:planner:pick",
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        from cogs.generators import _action_view, _gen_summary

        name = self.values[0]
        await interaction.response.defer(ephemeral=True, thinking=True)
        data = await _generators()
        if name == "__none__" or not any(g.get("name") == name for g in data):
            await interaction.followup.send("That generator couldn't be found.", ephemeral=True)
            return
        await interaction.followup.send(
            _gen_summary(data, name), view=_action_view(data, name), ephemeral=True
        )


class PlannerView(discord.ui.View):
    def __init__(self, rows: Optional[List[Tuple[dict, float]]] = None) -> None:
        super().__init__(timeout=None)
        self.add_item(PlannerPick(rows))


def _planner_kwargs(rows: List[Tuple[dict, float]]) -> dict:
    return {"view": PlannerView(rows)} if rows else {}


class PlannerButton(discord.ui.Button):
    """Persistent 'Planner' button: all servers on home, one server in a server menu."""

    def __init__(self, server: Optional[str] = None) -> None:
        super().__init__(
            label="Planner",
            style=discord.ButtonStyle.primary,
            custom_id=f"oao:menu:planner:{server}" if server else "oao:nav:planner",
        )
        self.server = server

    async def callback(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        rows = plan(await _generators(), server=self.server)
        await interaction.followup.send(
            embed=build_planner_embed(rows, server=self.server),
            ephemeral=True,
            **_planner_kwargs(rows),
        )


class LeaderboardButton(discord.ui.Button):
    """Persistent 'Leaderboard' button: all servers on home, one server in a server menu."""

    def __init__(self, server: Optional[str] = None) -> None:
        super().__init__(
            label="Leaderboard",
            style=discord.ButtonStyle.primary,
            custom_id=f"oao:menu:leaderboard:{server}" if server else "oao:nav:leaderboard",
        )
        self.server = server

    async def callback(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        counts = await read_refuel_log(interaction.client, server=self.server)
        await interaction.followup.send(
            embed=build_leaderboard_embed(counts, server=self.server), ephemeral=True
        )


def weekly_channel_id() -> int:
    return WEEKLY_CHANNEL_ID or STATS_CHANNEL_ID or ALERT_CHANNEL_ID or LOG_CHANNEL_ID


class ReportsCog(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        bot.add_view(PlannerView())  # old planner posts keep working after restarts
        self.weekly_post.start()

    def cog_unload(self) -> None:
        self.weekly_post.cancel()

    @app_commands.command(name="oao_stale", description=f"Generators not refuelled in the bot for {STALE_DAYS:g}+ days.")
    async def oao_stale(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        await interaction.followup.send(embed=build_stale_embed(find_stale(await _generators())), ephemeral=True)

    @app_commands.command(name="oao_planner", description=f"What runs out in the next {PLANNER_DAYS:g} days (posts in this channel).")
    async def oao_planner(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        rows = plan(await _generators())
        await interaction.followup.send(embed=build_planner_embed(rows), **_planner_kwargs(rows))

    @app_commands.command(name="oao_leaderboard", description="Who refuelled the most generators in the last 7 days.")
    async def oao_leaderboard(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        counts = await read_refuel_log(self.bot)
        await interaction.followup.send(embed=build_leaderboard_embed(counts))

    @tasks.loop(time=dt.time(hour=WEEKLY_POST_HOUR_UTC, minute=0, tzinfo=dt.timezone.utc))
    async def weekly_post(self) -> None:
        if now_utc().weekday() != WEEKLY_POST_WEEKDAY:
            return
        ch = self.bot.get_channel(weekly_channel_id())
        if not isinstance(ch, discord.TextChannel):
            log.warning("weekly_post: no channel (set WEEKLY_CHANNEL_ID); skipping.")
            return
        try:
            rows = plan(await _generators())
            texts = await _log_texts(self.bot)
            counts = None if texts is None else count_refuels(texts)
            await ch.send(
                embeds=[build_planner_embed(rows), build_leaderboard_embed(counts)],
                **_planner_kwargs(rows),
            )
            shout = shoutout_text(counts or Counter(), refuel_user_ids(texts or []))
            if shout:
                await ch.send(shout, allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False))
        except Exception as e:  # noqa: BLE001 - task must never die
            log.exception("weekly_post failed: %s", e)

    @weekly_post.before_loop
    async def _before_weekly(self) -> None:
        await self.bot.wait_until_ready()
        log.info(
            "Weekly planner + leaderboard post: every %s at %02d:00 UTC",
            _WEEKDAYS[WEEKLY_POST_WEEKDAY % 7], WEEKLY_POST_HOUR_UTC,
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(ReportsCog(bot))
