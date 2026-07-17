"""Regression: self-heal dashboard post when state was wiped by a deploy."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import discord
import pytest

from cogs.dashboard import DashboardCog


class _FakeChannel(discord.TextChannel):
    # Bypass discord.py's __init__ (which requires real state) — we only
    # need `send()` and `isinstance(x, discord.TextChannel)` to pass.
    def __init__(self):
        self.send = AsyncMock()


@pytest.mark.asyncio
async def test_self_heal_posts_when_empty_and_channel_configured():
    fake_channel = _FakeChannel()
    fake_msg = MagicMock()
    fake_msg.id = 5555
    fake_msg.channel = MagicMock()
    fake_msg.channel.id = 12345
    fake_channel.send.return_value = fake_msg

    fake_bot = MagicMock()
    fake_bot.get_channel = MagicMock(return_value=fake_channel)

    cog = object.__new__(DashboardCog)   # skip __init__ (would start task loop)
    cog.bot = fake_bot

    immediate_refresh = AsyncMock()
    with patch("cogs.dashboard.DASHBOARD_CHANNEL_ID", 12345), patch(
        "state.state.all_dashboards", new=AsyncMock(return_value={})
    ), patch(
        "state.state.register_dashboard", new=AsyncMock()
    ) as register, patch(
        "cogs.dashboard.refresh_dashboard", new=immediate_refresh
    ):
        await cog._self_heal_if_empty()

    fake_channel.send.assert_awaited_once()
    register.assert_awaited_once()
    # Regression: an immediate refresh must fire so users don't wait 5 min
    # to see the stats embed.
    immediate_refresh.assert_awaited_once()


@pytest.mark.asyncio
async def test_self_heal_noop_when_dashboards_present():
    fake_bot = MagicMock()
    fake_bot.get_channel = MagicMock()

    cog = object.__new__(DashboardCog)
    cog.bot = fake_bot

    with patch("cogs.dashboard.DASHBOARD_CHANNEL_ID", 12345), patch(
        "state.state.all_dashboards",
        new=AsyncMock(return_value={12345: MagicMock()}),
    ):
        await cog._self_heal_if_empty()

    fake_bot.get_channel.assert_not_called()


@pytest.mark.asyncio
async def test_self_heal_noop_when_channel_not_configured():
    cog = object.__new__(DashboardCog)
    cog.bot = MagicMock()

    with patch("cogs.dashboard.DASHBOARD_CHANNEL_ID", 0), patch(
        "state.state.all_dashboards", new=AsyncMock(return_value={})
    ):
        await cog._self_heal_if_empty()

    cog.bot.get_channel.assert_not_called()
