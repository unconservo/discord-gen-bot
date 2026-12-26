"""Stats cog — /oao_stats slash command and a daily scheduled snapshot post.

Posts a public embed summarising per-server generator status (total, critical,
low, healthy) plus dino-feed TP and spam-zone counts. The daily loop fires
once per day at `STATS_POST_HOUR_UTC`.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import discord
from discord import app_commands
from discord.ext import commands, tasks

from api_client import api_client
from config import (
    ALERT_CHANNEL_ID,
    API_GET,
    API_RATHOLES,
    API_SERVER_SUMMARY,
    DASHBOARD_REFRESH_INTERVAL_MIN,
    LOG_CHANNEL_ID,
    SERVERS,
    STATS_CHANNEL_ID,
    STATS_POST_HOUR_UTC,
)
from utils import effective_days

log = logging.getLogger(__name__)


def count_generators(raw, server: str):
    """Time-aware counts for one server from the generator list, or None if unavailable."""
    if not isinstance(raw, list):
        return None
    counts = {"generators": 0, "critical": 0, "low": 0, "healthy": 0, "ran_out": 0}
    for g in raw:
        if not isinstance(g, dict) or str(g.get("server")) != str(server):
            continue
        try:
            remaining = effective_days(float(g["days"]), g.get("updated_at"))
        except (KeyError, TypeError, ValueError):
            continue
        counts["generators"] += 1
        counts[_classify_gen(remaining)] += 1
        counts["ran_out"] += remaining <= 0
    return counts


def _classify_gen(days: float) -> str:
    from config import CRITICAL_DAYS, LOW_DAYS  # local import to avoid cycles
    if days <= CRITICAL_DAYS:
        return "critical"
    if days <= LOW_DAYS:
        return "low"
    return "healthy"


async def build_stats_embed() -> discord.Embed:
    """Compose the stats snapshot embed from the two summary endpoints."""
    embed = discord.Embed(
        title="OAO Servers Snapshot",
        color=0x2ECC71,
        timestamp=dt.datetime.now(dt.timezone.utc),
    )

    # All 13 backend calls run at once with one overall time cap, so a slow PHP
    # backend can't leave /oao_stats "thinking" for minutes.
    calls = {("summary", sv): api_client.get(API_SERVER_SUMMARY, {"server": sv}) for sv in SERVERS}
    calls.update({("ratholes", sv): api_client.get(API_RATHOLES, {"server": sv}) for sv in SERVERS})
    calls[("gens", "")] = api_client.get(API_GET)
    results = await _gather_capped(calls, STATS_TIMEOUT_SECONDS)

    summaries: dict[str, dict] = {}
    rathole_counts: dict[str, int] = {}
    raw = results.get(("gens", ""))
    for server in SERVERS:
        summary = results.get(("summary", server))
        summaries[server] = summary if isinstance(summary, dict) and "error" not in summary else {}
        rh = results.get(("ratholes", server))
        rathole_counts[server] = len(rh) if isinstance(rh, list) else 0
        counts = count_generators(raw, server)
        if counts and counts["generators"]:
            summaries[server] = {**summaries[server], **counts}
    if any(v is None for v in results.values()):
        embed.set_author(name="Some servers didn't answer in time - partial snapshot")

    total_gens = 0
    total_critical = 0
    total_ratholes = 0
    for server in SERVERS:
        s = summaries.get(server, {})
        gens = int(s.get("generators", 0))
        critical = int(s.get("critical", 0))
        low = int(s.get("low", 0))
        healthy = int(s.get("healthy", 0))
        dino = int(s.get("dino_feed", 0))
        spam = int(s.get("spam_zones", 0))
        ratholes = int(rathole_counts.get(server, 0))

        total_gens += gens
        total_critical += critical
        total_ratholes += ratholes

        # Colour-code the row based on generator fuel state:
        #   red    -> any critical
        #   yellow -> any low but no critical
        #   green  -> all healthy
        #   white  -> backend gave us nothing / server offline
        if not s:
            status_icon = "\N{MEDIUM WHITE CIRCLE}"
        elif critical > 0:
            status_icon = "\N{LARGE RED CIRCLE}"
        elif low > 0:
            status_icon = "\N{LARGE YELLOW CIRCLE}"
        else:
            status_icon = "\N{LARGE GREEN CIRCLE}"

        embed.add_field(
            name=f"{status_icon} Server {server}",
            value=(
                f"Generators: **{gens}**  |  "
                + (f"Ran out: **{int(s['ran_out'])}**  |  " if s.get("ran_out") else "")
                + f"Critical: **{critical}**\n"
                f"Low: {low}  |  Healthy: {healthy}\n"
                f"Dino TPs: {dino}  |  Spam Zones: {spam}  |  Ratholes: {ratholes}"
            ),
            inline=False,
        )

    embed.description = (
        f"**Total generators:** {total_gens}   |   "
        f"**Critical:** {total_critical}   |   "
        f"**Ratholes:** {total_ratholes}"
    )
    embed.set_footer(text=f"Auto-updating every {DASHBOARD_REFRESH_INTERVAL_MIN} min")
    return embed


STATS_TIMEOUT_SECONDS = 40


async def _gather_capped(calls: dict, timeout: float) -> dict:
    """Run coroutines concurrently; anything unfinished after `timeout` -> None."""
    tasks_ = {key: asyncio.ensure_future(coro) for key, coro in calls.items()}
    done, pending = await asyncio.wait(tasks_.values(), timeout=timeout)
    for t in pending:
        t.cancel()
    out = {}
    for key, t in tasks_.items():
        out[key] = t.result() if t in done and not t.exception() else None
    if pending:
        log.warning("stats: %d backend call(s) timed out after %ss", len(pending), timeout)
    return out


def _default_stats_channel_id() -> int:
    return STATS_CHANNEL_ID or ALERT_CHANNEL_ID or LOG_CHANNEL_ID


class StatsCog(commands.Cog):
    """Owns /oao_stats and the daily-snapshot loop."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.daily_snapshot.start()

    def cog_unload(self) -> None:
        self.daily_snapshot.cancel()

    @app_commands.command(
        name="oao_stats",
        description="Post a snapshot of all servers (public in this channel).",
    )
    async def oao_stats(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        try:
            embed = await build_stats_embed()
            await interaction.followup.send(embed=embed)
        except Exception as e:  # noqa: BLE001
            log.exception("oao_stats command failed: %s", e)
            await interaction.followup.send(
                "Failed to build stats snapshot.", ephemeral=True
            )

    @tasks.loop(
        time=dt.time(hour=STATS_POST_HOUR_UTC, minute=0, tzinfo=dt.timezone.utc)
    )
    async def daily_snapshot(self) -> None:
        channel_id = _default_stats_channel_id()
        if not channel_id:
            log.debug("daily_snapshot: no channel configured; skipping.")
            return
        channel = self.bot.get_channel(channel_id)
        if not isinstance(channel, discord.TextChannel):
            log.debug(
                "daily_snapshot: channel id %s not resolvable to a text channel.",
                channel_id,
            )
            return
        try:
            embed = await build_stats_embed()
            await channel.send(embed=embed)
        except Exception as e:  # noqa: BLE001 — task must never die
            log.exception("daily_snapshot post failed: %s", e)

    @daily_snapshot.before_loop
    async def _before_daily(self) -> None:
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(StatsCog(bot))
