"""Dashboard cog — top-level menu, /oao_dashboard slash command, auto-refresh."""

from __future__ import annotations

import asyncio
import logging

import discord
from discord import app_commands
from discord.ext import commands, tasks

from api_client import api_client
from config import API_GET, API_RATHOLES, API_SERVER_SUMMARY, DASHBOARD_CHANNEL_ID, DASHBOARD_REFRESH_INTERVAL_MIN, SERVERS
from cogs.dinos import DinoFeedMenuButton
from cogs.generators import GeneratorsMenuButton, refresh_dashboard
from cogs.ratholes import RatholeMenuButton
from cogs.spam_zones import SpamMenuButton
from cogs import zones
from cogs.zones import ZonesMenuButton
from state import state

log = logging.getLogger(__name__)


# =========================================================================
# NAV BUTTONS
# =========================================================================
class HomeButton(discord.ui.Button):
    def __init__(self) -> None:
        super().__init__(
            label="Home",
            style=discord.ButtonStyle.secondary,
            custom_id="oao:nav:home",
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        await interaction.response.edit_message(
            content="OAO Control Center\n\nSelect Server",
            embed=None,
            view=ServerSelectionView(),
        )


class BackButton(discord.ui.Button):
    def __init__(self, server: str) -> None:
        super().__init__(
            label="Server Home",
            style=discord.ButtonStyle.secondary,
            custom_id=f"oao:nav:back:{server}",
        )
        self.server = server

    async def callback(self, interaction: discord.Interaction) -> None:
        await interaction.response.edit_message(
            content=f"Server {self.server}",
            embed=None,
            view=ServerMenuView(self.server),
        )


# =========================================================================
# SERVER SELECTION
# =========================================================================
class ServerButton(discord.ui.Button):
    def __init__(self, server: str) -> None:
        super().__init__(
            label=server,
            style=discord.ButtonStyle.primary,
            custom_id=f"oao:server:{server}",
        )
        self.server = server

    async def callback(self, interaction: discord.Interaction) -> None:
        from cogs.stats import count_generators  # lazy - avoid import cycle

        await interaction.response.defer()
        summary, ratholes_data, gens_raw = await asyncio.gather(
            api_client.get(API_SERVER_SUMMARY, {"server": self.server}),
            api_client.get(API_RATHOLES, {"server": self.server}),
            api_client.get(API_GET),
        )
        if not isinstance(summary, dict):
            summary = {}
        # Count generators in the bot (fuel counts down from last refuel), so this
        # matches alerts / planner. PHP summary is only a fallback.
        counts = count_generators(gens_raw, self.server)
        if counts and counts["generators"]:
            summary = {**summary, **counts}

        rathole_count = len(ratholes_data) if isinstance(ratholes_data, list) else 0

        # If BOTH calls came back empty, the backend is unreachable — bail
        # with a friendly error instead of showing a card full of zeros.
        backend_down = not summary and not isinstance(ratholes_data, list)
        if backend_down:
            try:
                await interaction.edit_original_response(
                    content=(
                        f":warning: Backend API is unreachable "
                        f"(t-doc.co.za timed out). Try again in a moment."
                    ),
                    embed=None,
                    view=ServerMenuView(self.server),
                )
            except discord.NotFound:
                pass  # interaction already expired — nothing we can do
            return

        embed = discord.Embed(
            title=f"Server {self.server} Status", color=0x00FF99
        )
        embed.add_field(
            name="Generators",
            value=(
                f"Total: {summary.get('generators', 0)}\n"
                + (f"Ran out: {summary['ran_out']}\n" if summary.get("ran_out") else "")
                + f"Critical: {summary.get('critical', 0)}\n"
                f"Low: {summary.get('low', 0)}\n"
                f"Healthy: {summary.get('healthy', 0)}"
            ),
            inline=False,
        )
        embed.add_field(
            name="Defense Dino Feed TPs",
            value=f"TP Locations: {summary.get('dino_feed', 0)}",
            inline=False,
        )
        embed.add_field(
            name="Spam",
            value=f"Zones: {summary.get('spam_zones', 0)}",
            inline=False,
        )
        embed.add_field(
            name="Ratholes",
            value=f"Locations: {rathole_count}",
            inline=False,
        )
        try:
            await interaction.edit_original_response(
                content=None, embed=embed, view=ServerMenuView(self.server)
            )
        except discord.NotFound:
            # Interaction token expired (backend was slow → 15-min token
            # already gone). Nothing else we can do here.
            log.info(
                "ServerButton edit failed — interaction token expired "
                "for server %s.",
                self.server,
            )


class ServerSelectionView(discord.ui.View):
    def __init__(self) -> None:
        super().__init__(timeout=None)
        for server in SERVERS:
            self.add_item(ServerButton(server))
        from cogs.find import FindButton  # lazy - avoid circular import
        from cogs.reports import LeaderboardButton, PlannerButton

        self.add_item(FindButton())
        self.add_item(PlannerButton())
        self.add_item(LeaderboardButton())


class ServerMenuView(discord.ui.View):
    def __init__(self, server: str) -> None:
        super().__init__(timeout=None)
        self.server = server
        zones.warm(server)
        self.add_item(GeneratorsMenuButton(server))
        self.add_item(DinoFeedMenuButton(server))
        try:
            from cogs.tp_check import TPCheckMenuButton  # avoid circular import
            self.add_item(TPCheckMenuButton(server))
        except ImportError as e:
            log.warning(
                "TPCheckMenuButton unavailable — cogs/tp_check.py not deployed? %s", e,
            )
        self.add_item(RatholeMenuButton(server))
        self.add_item(SpamMenuButton(server))
        self.add_item(ZonesMenuButton(server))
        from cogs.reports import LeaderboardButton, PlannerButton  # lazy - avoid cycle

        self.add_item(PlannerButton(server))
        self.add_item(LeaderboardButton(server))
        self.add_item(HomeButton())


# =========================================================================
# DASHBOARD COG
# =========================================================================
class DashboardCog(commands.Cog):
    """Registers the /oao_dashboard slash command and the auto-refresh loop."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.auto_refresh.start()

    def cog_unload(self) -> None:
        self.auto_refresh.cancel()

    async def cog_load(self) -> None:
        """Register persistent views (backlog #1)."""
        self.bot.add_view(ServerSelectionView())
        for server in SERVERS:
            self.bot.add_view(ServerMenuView(server))
        log.info("Registered persistent views for %d server(s).", len(SERVERS))

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        """Rehydrate saved dashboard message references (backlog #1)."""
        await self._rehydrate_dashboards()
        await self._self_heal_if_empty()

    async def _self_heal_if_empty(self) -> None:
        """Auto-post a dashboard if we booted with zero registered ones.

        Prevents the "stats don't update after Railway deploy" issue —
        Railway wipes the local state file, so unless the user runs
        /oao_dashboard again after every deploy, auto_refresh has nothing
        to update. Set DASHBOARD_CHANNEL_ID env var to make this automatic.
        """
        if not DASHBOARD_CHANNEL_ID:
            return
        dashboards = await state.all_dashboards()
        if dashboards:
            return
        channel = self.bot.get_channel(DASHBOARD_CHANNEL_ID)
        if not isinstance(channel, discord.TextChannel):
            log.warning(
                "DASHBOARD_CHANNEL_ID=%s is not a text channel the bot can see.",
                DASHBOARD_CHANNEL_ID,
            )
            return
        try:
            # Stats-only channel: no interactive view attached.
            msg = await channel.send(
                "OAO Control Center — loading server stats…"
            )
            await state.register_dashboard(msg.channel.id, msg)
            log.info(
                "Auto-posted self-healing dashboard to channel %s (message %s).",
                msg.channel.id,
                msg.id,
            )
            # Kick an immediate refresh so users see stats right away
            # instead of waiting up to 5 min for the next auto_refresh tick.
            try:
                await refresh_dashboard(self.bot)
            except Exception as e:  # noqa: BLE001
                log.warning("Immediate refresh after self-heal failed: %s", e)
        except discord.DiscordException as e:
            log.warning("Self-heal dashboard post failed: %s", e)

    async def _rehydrate_dashboards(self) -> None:
        entries = state.load_persisted()
        if not entries:
            return
        loaded = 0
        for channel_id, message_id in entries:
            channel = self.bot.get_channel(channel_id)
            if not isinstance(channel, discord.TextChannel):
                continue
            try:
                msg = await channel.fetch_message(message_id)
                # Bypass persistence write here — we're reading, not adding new.
                async with state.lock():
                    state.dashboard_messages[channel_id] = msg
                loaded += 1
            except (discord.NotFound, discord.Forbidden):
                continue
            except discord.DiscordException as e:
                log.warning("Failed to rehydrate dashboard %s/%s: %s", channel_id, message_id, e)
        log.info("Rehydrated %d dashboard message(s).", loaded)

    @app_commands.command(
        name="oao_dashboard", description="Open the OAO Control Center."
    )
    async def oao_dashboard(self, interaction: discord.Interaction) -> None:
        """Manual, on-demand OAO Control Center — server selector only.

        NOT registered for auto-refresh: the auto-updating stats snapshot
        lives in DASHBOARD_CHANNEL_ID and this menu stays untouched so
        users can navigate their server sub-menus without the message
        being edited out from under them every 5 min.
        """
        await interaction.response.defer()
        await interaction.followup.send(
            "OAO Control Center\n\nSelect Server", view=ServerSelectionView()
        )

    @tasks.loop(minutes=DASHBOARD_REFRESH_INTERVAL_MIN)
    async def auto_refresh(self) -> None:
        """Bug fix #1 — periodically re-render registered dashboards."""
        try:
            await refresh_dashboard(self.bot)
        except Exception as e:  # noqa: BLE001 — task must never die
            log.exception("auto_refresh failed: %s", e)

    @auto_refresh.before_loop
    async def _before_auto_refresh(self) -> None:
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(DashboardCog(bot))
