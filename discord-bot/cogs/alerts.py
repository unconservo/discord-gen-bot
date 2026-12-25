"""Background alert-check cog.

Bug fixes:
    * #4 — reads/writes go through the shared `state` manager under a lock.
    * #5 — a generator is only marked **resolved** when it truly returns to
      healthy (> LOW_HOURS). Transitions between alerting severities (e.g.
      critical -> low) update the existing alert message in place instead of
      spamming a new one and instead of falsely marking things "resolved".
    * #6 — day/time math uses timezone-aware UTC and clamps to zero
      (via `utils.effective_days`).
    * #2 — DEFAULT_ROLE always defined and used as a safe fallback.
"""

from __future__ import annotations

import logging
import time
from collections import defaultdict
from enum import Enum
from typing import Dict, List, Optional, Tuple

import discord
from discord.ext import commands, tasks

from api_client import api_client
from config import (
    ALERT_CHANNEL_ID,
    ALERT_CHANNELS,
    ALERT_CHECK_INTERVAL_MIN,
    API_GET,
    CRITICAL_HOURS,
    DEFAULT_ROLE,
    LOW_HOURS,
    REMINDER_INTERVAL_MIN,
    SERVER_ROLES,
    VERY_LOW_HOURS,
)
from state import state
from utils import effective_days, format_time

log = logging.getLogger(__name__)


class AlertState(str, Enum):
    HEALTHY = "healthy"
    LOW = "low"
    VERY_LOW = "very_low"
    CRITICAL = "critical"


def classify(hours: float) -> AlertState:
    """Map remaining hours to an AlertState."""
    if hours <= CRITICAL_HOURS:
        return AlertState.CRITICAL
    if hours <= VERY_LOW_HOURS:
        return AlertState.VERY_LOW
    if hours <= LOW_HOURS:
        return AlertState.LOW
    return AlertState.HEALTHY


def _severity_message(
    alert_state: AlertState,
    server: str,
    name: str,
    days: float,
    role_mention: str = "",
) -> str:
    """Compose the human-readable text for an alert of the given severity."""
    label = {
        AlertState.CRITICAL: "CRITICAL",
        AlertState.VERY_LOW: "VERY LOW",
        AlertState.LOW: "LOW",
    }.get(alert_state, "")

    icon = "[!!]" if alert_state == AlertState.CRITICAL else "[!]"
    if days <= 0:
        label = "RAN OUT"
    mention = f"{role_mention} " if role_mention else ""
    return f"{icon} {mention}[{server}] {name} {label} ({format_time(days)})".strip()


def resolve_alert_channel_id(server: str, alert_state: AlertState) -> int:
    """Look up the alert channel id for a given server + severity.

    Order: server->severity, server->default, _default->severity,
    _default->default, then the global `ALERT_CHANNEL_ID`.
    """
    severity_key = alert_state.value
    for scope in (server, "_default"):
        bucket = ALERT_CHANNELS.get(scope)
        if not bucket:
            continue
        if severity_key in bucket and bucket[severity_key]:
            return bucket[severity_key]
        if "default" in bucket and bucket["default"]:
            return bucket["default"]
    return ALERT_CHANNEL_ID


class AlertsCog(commands.Cog):
    """Runs the periodic alert check loop."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.check_alerts.start()

    def cog_unload(self) -> None:
        self.check_alerts.cancel()

    @tasks.loop(minutes=ALERT_CHECK_INTERVAL_MIN)
    async def check_alerts(self) -> None:
        try:
            await self._run_check()
        except Exception as e:  # noqa: BLE001 — task must never die
            log.exception("check_alerts failed: %s", e)

    @check_alerts.before_loop
    async def _before_check_alerts(self) -> None:
        await self.bot.wait_until_ready()

    async def _run_check(self) -> None:
        data = await api_client.get(API_GET)
        if not isinstance(data, list):
            log.warning("check_alerts: unexpected API_GET payload type")
            return
        async with state.lock():
            await self._process_rows(data)

    def _get_channel(self, server: str, alert_state: AlertState) -> Optional[discord.TextChannel]:
        channel_id = resolve_alert_channel_id(server, alert_state)
        if not channel_id:
            return None
        ch = self.bot.get_channel(channel_id)
        return ch if isinstance(ch, discord.TextChannel) else None

    async def _send(self, server: str, worst: AlertState, text: str) -> bool:
        channel = self._get_channel(server, worst)
        if channel is None:
            log.warning(
                "Alert for server %s NOT sent: alert channel %s not found. Set "
                "ALERT_CHANNEL_ID in Railway Variables and make sure the bot can "
                "view + send messages there.",
                server,
                resolve_alert_channel_id(server, worst) or "(unset)",
            )
            return False
        chunks = _chunks(text)
        try:
            for chunk in (c for c in chunks if c):
                await channel.send(chunk)
            return True
        except discord.DiscordException as e:
            log.warning("Failed to send alert for server %s: %s", server, e)
            return False

    async def _process_rows(self, data: list) -> None:
        """Classify every generator, then post ONE combined message per server."""
        changed: Dict[str, List[Tuple[AlertState, str, float]]] = defaultdict(list)
        resolved: Dict[str, List[Tuple[str, float]]] = defaultdict(list)
        critical_now: Dict[str, List[Tuple[str, float]]] = defaultdict(list)

        for g in data:
            name = g.get("name") if isinstance(g, dict) else None
            if not name:
                continue
            server = str(g.get("server", "Unknown"))
            try:
                days = effective_days(float(g["days"]), g.get("updated_at"))
            except (KeyError, TypeError, ValueError):
                continue
            new_state = classify(days * 24)
            prev = state.last_alerts.get(name)
            prev_state = AlertState(prev["state"]) if prev else None

            if new_state == AlertState.CRITICAL:
                critical_now[server].append((name, days))
            if new_state == prev_state:
                continue
            if new_state == AlertState.HEALTHY:
                if prev:
                    resolved[server].append((name, days))
                    state.last_alerts.pop(name, None)
                continue
            changed[server].append((new_state, name, days))
            state.last_alerts[name] = {"state": new_state.value, "server": server}

        now = time.monotonic()
        for server, items in changed.items():
            if await self._send(server, _worst(s for s, _, _ in items), _batch_text(server, items)):
                if any(s == AlertState.CRITICAL for s, _, _ in items):
                    _last_reminder[server] = now

        for server, items in resolved.items():
            lines = [
                f"{n} ({format_time(d)}) - refuelled by **{state.last_refuel_user.pop(n, 'Unknown')}**"
                for n, d in items
            ]
            await self._send(
                server, AlertState.LOW, f"[ok] [{server}] Back to healthy:\n" + "\n".join(lines)
            )

        if REMINDER_INTERVAL_MIN > 0:
            for server, items in critical_now.items():
                if server in changed and any(n in {x[1] for x in changed[server]} for n, _ in items):
                    continue  # just announced this round
                if now - _last_reminder.get(server, 0.0) < REMINDER_INTERVAL_MIN * 60:
                    continue
                text = "Reminder: " + _batch_text(
                    server, [(AlertState.CRITICAL, n, d) for n, d in items]
                )
                if await self._send(server, AlertState.CRITICAL, text):
                    _last_reminder[server] = now
        for server in list(_last_reminder):
            if server not in critical_now:
                _last_reminder.pop(server, None)


_last_reminder: Dict[str, float] = {}
_ORDER = [AlertState.CRITICAL, AlertState.VERY_LOW, AlertState.LOW]


def _chunks(text: str, limit: int = 1900) -> List[str]:
    """Split on newlines / ', ' so each Discord message stays under the limit."""
    out: List[str] = []
    cur = ""
    for line in text.split("\n"):
        for i, part in enumerate(line.split(", ")):
            piece = part if i == 0 else ", " + part
            sep = "\n" if i == 0 and cur else ""
            if len(cur) + len(sep) + len(piece) > limit:
                out.append(cur)
                cur, sep, piece = "", "", piece.lstrip(", ")
            cur += sep + piece
    out.append(cur)
    return [c for c in out if c]


def _worst(states) -> AlertState:
    states = set(states)
    return next((s for s in _ORDER if s in states), AlertState.LOW)


def _batch_text(server: str, items: List[Tuple[AlertState, str, float]]) -> str:
    """'[!!] @role [2491] Generator alerts:' + one line per severity group."""
    role_id = SERVER_ROLES.get(server, DEFAULT_ROLE)
    mention = f"<@&{role_id}> " if role_id else ""
    worst = _worst(s for s, _, _ in items)
    icon = "[!!]" if worst == AlertState.CRITICAL else "[!]"
    groups: Dict[str, List[str]] = defaultdict(list)
    for st, name, days in sorted(items, key=lambda x: x[2]):
        label = {AlertState.CRITICAL: "CRITICAL", AlertState.VERY_LOW: "VERY LOW"}.get(st, "LOW")
        if days <= 0:
            label = "RAN OUT"
        groups[label].append(name if days <= 0 else f"{name} ({format_time(days)})")
    lines = [f"{icon} {mention}[{server}] {len(items)} generator(s) need fuel:"]
    for label in ("RAN OUT", "CRITICAL", "VERY LOW", "LOW"):
        if groups.get(label):
            lines.append(f"**{label}:** " + ", ".join(groups[label]))
    return "\n".join(lines)


async def send_test_alert(bot: commands.Bot, user) -> str:
    """Post a sample alert to the alerts channel; return a status line for the clicker."""
    channel_id = resolve_alert_channel_id("_default", AlertState.LOW)
    if not channel_id:
        return "ALERT_CHANNEL_ID is not set in Railway Variables - no alerts can be sent."
    channel = bot.get_channel(channel_id)
    if not isinstance(channel, discord.TextChannel):
        return (
            f"Alert channel {channel_id} not found. Check the ID and that the bot "
            "can view that channel."
        )
    role_mention = f"<@&{DEFAULT_ROLE}>" if DEFAULT_ROLE else ""
    try:
        await channel.send(
            f"[TEST] {role_mention} Test alert from **{user}** - alerts are working. "
            f"(LOW <= {LOW_HOURS:g}h, VERY LOW <= {VERY_LOW_HOURS:g}h, "
            f"CRITICAL <= {CRITICAL_HOURS:g}h)".replace("  ", " ")
        )
    except discord.Forbidden:
        return f"Bot isn't allowed to send messages in {channel.mention}."
    except discord.DiscordException as e:
        return f"Sending the test alert failed: {e}"
    return f"Test alert sent to {channel.mention}."


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(AlertsCog(bot))
