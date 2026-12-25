"""Reports: stale generators, weekly refuel planner, refuel leaderboard."""

from __future__ import annotations

import datetime as dt
import logging
import re
from collections import Counter
from typing import List, Optional, Tuple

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
def plan(data: List[dict], horizon: float = PLANNER_DAYS) -> List[Tuple[dict, float]]:
    rows = [(g, r) for g in data if (r := _remaining(g)) is not None and r <= horizon]
    rows.sort(key=lambda x: x[1])
    return rows


def build_planner_embed(rows: List[Tuple[dict, float]], horizon: float = PLANNER_DAYS) -> discord.Embed:
    embed = discord.Embed(
        title=f"Refuel planner - next {horizon:g} days",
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
def count_refuels(messages: List[str]) -> Counter:
    counts: Counter = Counter()
    for text in messages:
        m = _REFUEL_RE.match(text or "")
        if m:
            counts[m.group(1)] += 1
    return counts


async def read_refuel_log(bot: commands.Bot, days: int = 7) -> Optional[Counter]:
    """Count refuels per user from the bot's own lines in the log channel."""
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
    return count_refuels(texts)


def build_leaderboard_embed(counts: Optional[Counter], days: int = 7) -> discord.Embed:
    embed = discord.Embed(title=f"Refuel leaderboard - last {days} days", color=0xF1C40F)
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


def weekly_channel_id() -> int:
    return WEEKLY_CHANNEL_ID or STATS_CHANNEL_ID or ALERT_CHANNEL_ID or LOG_CHANNEL_ID


class ReportsCog(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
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
        await interaction.followup.send(embed=build_planner_embed(plan(await _generators())))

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
            data = await _generators()
            await ch.send(embeds=[
                build_planner_embed(plan(data)),
                build_leaderboard_embed(await read_refuel_log(self.bot)),
            ])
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
