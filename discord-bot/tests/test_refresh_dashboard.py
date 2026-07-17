"""Regression: the periodic refresh_dashboard() must render the compact
stats snapshot embed, not the giant paginated generator list, so
auto-refresh doesn't flood the Discord channel."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import discord
import pytest

from cogs import generators


@pytest.mark.asyncio
async def test_refresh_dashboard_stats_channel_has_no_view():
    """Regression: messages in DASHBOARD_CHANNEL_ID are stats-only, no buttons."""
    fake_msg = MagicMock()
    fake_msg.edit = AsyncMock()

    with patch(
        "state.state.all_dashboards",
        new=AsyncMock(return_value={9999: fake_msg}),
    ), patch(
        "cogs.stats.build_stats_embed",
        new=AsyncMock(return_value=discord.Embed(title="OAO Servers Snapshot")),
    ), patch(
        "state.state.unregister_dashboard", new=AsyncMock(),
    ), patch(
        "config.DASHBOARD_CHANNEL_ID", 9999
    ):
        await generators.refresh_dashboard(bot=MagicMock())

    fake_msg.edit.assert_awaited_once()
    kwargs = fake_msg.edit.call_args.kwargs
    assert kwargs["view"] is None


@pytest.mark.asyncio
async def test_refresh_dashboard_skips_non_stats_channels():
    """Regression: /oao_dashboard messages (in a channel != DASHBOARD_CHANNEL_ID)
    must NOT be touched by auto_refresh — leaves users' navigation intact."""
    stats_msg = MagicMock()
    stats_msg.edit = AsyncMock()
    other_msg = MagicMock()
    other_msg.edit = AsyncMock()

    with patch(
        "state.state.all_dashboards",
        new=AsyncMock(return_value={9999: stats_msg, 12345: other_msg}),
    ), patch(
        "cogs.stats.build_stats_embed",
        new=AsyncMock(return_value=discord.Embed(title="OAO Servers Snapshot")),
    ), patch(
        "state.state.unregister_dashboard", new=AsyncMock(),
    ), patch(
        "config.DASHBOARD_CHANNEL_ID", 9999
    ):
        await generators.refresh_dashboard(bot=MagicMock())

    stats_msg.edit.assert_awaited_once()
    other_msg.edit.assert_not_awaited()


@pytest.mark.asyncio
async def test_refresh_dashboard_uses_stats_embed_not_generator_list():
    fake_message = MagicMock()
    fake_message.edit = AsyncMock()

    stats_embed = discord.Embed(title="OAO Servers Snapshot")

    with patch(
        "state.state.all_dashboards",
        new=AsyncMock(return_value={12345: fake_message}),
    ), patch(
        "cogs.stats.build_stats_embed",
        new=AsyncMock(return_value=stats_embed),
    ), patch(
        "state.state.unregister_dashboard", new=AsyncMock(),
    ):
        await generators.refresh_dashboard(bot=MagicMock())

    fake_message.edit.assert_awaited_once()
    kwargs = fake_message.edit.call_args.kwargs
    used_embed = kwargs["embed"]
    assert used_embed.title == "OAO Servers Snapshot"
    # It must NOT be the huge generator dashboard embed.
    assert used_embed.title != "Generator Dashboard"
    # Regression: content must be explicitly cleared so the placeholder
    # "OAO Control Center — loading…" text disappears after first refresh.
    assert kwargs["content"] is None


@pytest.mark.asyncio
async def test_refresh_dashboard_unregisters_stale_message():
    """Regression: if a registered dashboard message was deleted in Discord
    (NotFound), we must prune it from state so we don't retry forever."""
    fake_message = MagicMock()
    fake_message.edit = AsyncMock(side_effect=discord.NotFound(MagicMock(status=404), "gone"))

    unreg = AsyncMock()
    with patch(
        "state.state.all_dashboards",
        new=AsyncMock(return_value={999: fake_message}),
    ), patch(
        "cogs.stats.build_stats_embed",
        new=AsyncMock(return_value=discord.Embed(title="OAO Servers Snapshot")),
    ), patch(
        "state.state.unregister_dashboard", new=unreg,
    ):
        await generators.refresh_dashboard(bot=MagicMock())

    unreg.assert_awaited_once_with(999)


@pytest.mark.asyncio
async def test_refresh_dashboard_noop_when_no_registered_dashboards():
    with patch(
        "state.state.all_dashboards", new=AsyncMock(return_value={})
    ), patch(
        "cogs.stats.build_stats_embed",
        new=AsyncMock(return_value=discord.Embed(title="OAO Servers Snapshot")),
    ) as fake_build:
        await generators.refresh_dashboard(bot=MagicMock())
        fake_build.assert_not_awaited()
