"""Regression: the periodic refresh_dashboard() must render the compact
stats snapshot embed, not the giant paginated generator list, so
auto-refresh doesn't flood the Discord channel."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import discord
import pytest

from cogs import generators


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
