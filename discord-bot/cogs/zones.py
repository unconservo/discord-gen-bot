"""Zones cog — per-server list of named zones.

Zones are managed here (Add / Edit / Delete) and are the ONLY allowed values
for every "zone" field elsewhere in the bot (Generators subzone, Dino Feed,
Spam Zones, Ratholes, TP Check). Those forms render a dropdown built from
this list via `require_zone_names()` + `zone_label()`.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Dict, List, Optional, Tuple

import discord
from discord.ext import commands

from api_client import api_client
from config import API_ADD_ZONE, API_DELETE_ZONE, API_UPDATE_ZONE, API_ZONES

log = logging.getLogger(__name__)

# Discord must receive a response (e.g. a modal) within 3s, so zone loads
# that gate a modal get a short budget; the fetch keeps running in the
# background and fills the cache for the next click.
FAST_TIMEOUT_SECONDS = 2.5
CACHE_TTL_SECONDS = 600
MAX_OPTIONS = 25

_cache: Dict[str, Tuple[float, List[dict]]] = {}
_inflight: Dict[str, asyncio.Task] = {}


# =========================================================================
# DATA HELPERS (used by other cogs)
# =========================================================================
async def _load(server: str) -> List[dict]:
    data = await api_client.get(API_ZONES, {"server": server})
    rows = data if isinstance(data, list) else []
    rows = [r for r in rows if isinstance(r, dict) and r.get("zone_name")]
    rows.sort(key=lambda r: str(r["zone_name"]).lower())
    # Empty may mean a backend failure (api_client returns []), so never cache
    # it; also skip if invalidate() ran while this fetch was in flight.
    if rows and _inflight.get(server) is asyncio.current_task():
        _cache[server] = (time.monotonic(), rows)
    return rows


async def fetch_zones(server: str, *, use_cache: bool = True) -> List[dict]:
    cached = _cache.get(server)
    if use_cache and cached and time.monotonic() - cached[0] < CACHE_TTL_SECONDS:
        return cached[1]
    task = _inflight.get(server)
    if task is None or task.done():
        task = asyncio.ensure_future(_load(server))
        _inflight[server] = task
    return await asyncio.shield(task)


def invalidate(server: str) -> None:
    _cache.pop(server, None)
    _inflight.pop(server, None)


def warm(server: str) -> None:
    """Fire-and-forget cache prefetch (call when a server menu opens)."""
    try:
        asyncio.get_running_loop().create_task(fetch_zones(server))
    except RuntimeError:
        pass


def zone_names(rows: List[dict]) -> List[str]:
    return [str(r["zone_name"]) for r in rows]


async def require_zone_names(
    interaction: discord.Interaction, server: str, *, deferred: bool = False
) -> Optional[List[str]]:
    """Return zone names, or reply ephemerally and return None.

    deferred=False: interaction not yet responded (e.g. a modal will follow),
    so the load is capped at FAST_TIMEOUT_SECONDS. deferred=True: already
    deferred, reply via followup and wait as long as the API client does.
    """
    reply = interaction.followup.send if deferred else interaction.response.send_message
    try:
        task = fetch_zones(server)
        rows = await (task if deferred else asyncio.wait_for(task, FAST_TIMEOUT_SECONDS))
    except asyncio.TimeoutError:
        await reply(
            "Zones are still loading from the backend - please click again in a moment.",
            ephemeral=True,
        )
        return None
    except Exception:
        log.exception("Zone fetch failed for server %s", server)
        await reply("Couldn't load zones - please try again.", ephemeral=True)
        return None
    names = zone_names(rows)
    if not names:
        await reply(
            f"No zones exist for Server {server} yet. Open **Zones** in the "
            "server menu and add one first.",
            ephemeral=True,
        )
        return None
    return names


def api_error(resp) -> Optional[str]:
    if isinstance(resp, dict) and resp.get("error"):
        return str(resp["error"])
    return None


def zone_select(names: List[str], current: Optional[str] = None) -> discord.ui.Select:
    options = [
        discord.SelectOption(label=n[:100], value=n[:100], default=(n == current))
        for n in names[:MAX_OPTIONS]
    ]
    return discord.ui.Select(placeholder="Select a zone...", options=options)


def zone_label(select: discord.ui.Select) -> discord.ui.Label:
    return discord.ui.Label(text="Zone", component=select)


def selected(select: discord.ui.Select) -> str:
    return select.values[0] if select.values else ""


# =========================================================================
# MODALS
# =========================================================================
class ZoneAddModal(discord.ui.Modal, title="Add Zone"):
    zone_name = discord.ui.TextInput(label="Zone Name", max_length=100)

    def __init__(self, server: str) -> None:
        super().__init__()
        self.server = server

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        name = self.zone_name.value.strip()
        if not name:
            await interaction.followup.send("Zone name can't be empty.", ephemeral=True)
            return
        resp = await api_client.get(API_ADD_ZONE, {"server": self.server, "zone_name": name})
        invalidate(self.server)
        if err := api_error(resp):
            await interaction.followup.send(f"Couldn't add zone: {err}", ephemeral=True)
            return
        logger = getattr(interaction.client, "log_action", None)
        if logger:
            await logger(interaction.user, "ZONE_ADD", name, self.server)
        await interaction.followup.send(f"Zone **{name}** added.", ephemeral=True)


class ZoneRenameModal(discord.ui.Modal, title="Edit Zone"):
    zone_name = discord.ui.TextInput(label="Zone Name", max_length=100)

    def __init__(self, server: str, row: dict) -> None:
        super().__init__()
        self.server = server
        self.zone_id = row["id"]
        self.old_name = str(row["zone_name"])
        self.zone_name.default = self.old_name

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        name = self.zone_name.value.strip()
        if not name:
            await interaction.followup.send("Zone name can't be empty.", ephemeral=True)
            return
        resp = await api_client.get(
            API_UPDATE_ZONE,
            {"id": self.zone_id, "server": self.server, "zone_name": name},
        )
        invalidate(self.server)
        if err := api_error(resp):
            await interaction.followup.send(f"Couldn't rename zone: {err}", ephemeral=True)
            return
        logger = getattr(interaction.client, "log_action", None)
        if logger:
            await logger(interaction.user, "ZONE_EDIT", f"{self.old_name} -> {name}", self.server)
        await interaction.followup.send(
            f"Zone **{self.old_name}** renamed to **{name}**.", ephemeral=True
        )


# =========================================================================
# SELECTS
# =========================================================================
def _row_options(rows: List[dict]) -> List[discord.SelectOption]:
    return [
        discord.SelectOption(label=str(r["zone_name"])[:100], value=str(r["id"]))
        for r in rows[:MAX_OPTIONS]
    ]


class ZoneEditSelect(discord.ui.Select):
    def __init__(self, server: str, rows: List[dict]) -> None:
        self.server = server
        self.rows = rows
        super().__init__(placeholder="Select zone to edit...", options=_row_options(rows))

    async def callback(self, interaction: discord.Interaction) -> None:
        row = next(r for r in self.rows if str(r["id"]) == self.values[0])
        await interaction.response.send_modal(ZoneRenameModal(self.server, row))


class ZoneDeleteSelect(discord.ui.Select):
    def __init__(self, server: str, rows: List[dict]) -> None:
        self.server = server
        self.rows = rows
        super().__init__(placeholder="Select zone to delete...", options=_row_options(rows))

    async def callback(self, interaction: discord.Interaction) -> None:
        row = next(r for r in self.rows if str(r["id"]) == self.values[0])
        await interaction.response.defer(ephemeral=True)
        resp = await api_client.get(API_DELETE_ZONE, {"id": row["id"], "server": self.server})
        invalidate(self.server)
        if err := api_error(resp):
            await interaction.followup.send(f"Couldn't delete zone: {err}", ephemeral=True)
            return
        logger = getattr(interaction.client, "log_action", None)
        if logger:
            await logger(interaction.user, "ZONE_DELETE", str(row["zone_name"]), self.server)
        await interaction.followup.send(
            f"Deleted zone **{row['zone_name']}**.", ephemeral=True
        )


class _SingleSelectView(discord.ui.View):
    def __init__(self, item: discord.ui.Select) -> None:
        super().__init__(timeout=120)
        self.add_item(item)


# =========================================================================
# MAIN VIEW
# =========================================================================
def zones_embed(server: str, rows: List[dict]) -> discord.Embed:
    embed = discord.Embed(title=f"Zones - Server {server}", color=0x3498DB)
    if not rows:
        embed.description = "No zones yet.\n\nClick **Add Zone** to create one."
    else:
        embed.description = "\n".join(f"• {r['zone_name']}" for r in rows)
        footer = f"{len(rows)} zone(s)"
        if len(rows) > MAX_OPTIONS:
            footer += f" - only the first {MAX_OPTIONS} appear in dropdowns"
        embed.set_footer(text=footer)
    return embed


class ZonesView(discord.ui.View):
    def __init__(self, server: str, rows: List[dict]) -> None:
        super().__init__(timeout=None)
        self.server = server
        self.rows = rows
        from cogs.dashboard import BackButton  # lazy import to avoid cycle

        self.add_item(BackButton(server))

    async def _show(self, interaction: discord.Interaction) -> None:
        rows = await fetch_zones(self.server, use_cache=False)
        await interaction.edit_original_response(
            content=None, embed=zones_embed(self.server, rows), view=ZonesView(self.server, rows)
        )

    async def _rows_or_reply(self, interaction: discord.Interaction) -> List[dict]:
        await interaction.response.defer(ephemeral=True)
        rows = await fetch_zones(self.server)
        if not rows:
            await interaction.followup.send("No zones yet.", ephemeral=True)
        return rows

    @discord.ui.button(label="Add Zone", style=discord.ButtonStyle.success, row=0)
    async def add_btn(self, interaction: discord.Interaction, _b: discord.ui.Button) -> None:
        await interaction.response.send_modal(ZoneAddModal(self.server))

    @discord.ui.button(label="Edit Zone", style=discord.ButtonStyle.primary, row=0)
    async def edit_btn(self, interaction: discord.Interaction, _b: discord.ui.Button) -> None:
        rows = await self._rows_or_reply(interaction)
        if not rows:
            return
        await interaction.followup.send(
            "Select zone to edit",
            view=_SingleSelectView(ZoneEditSelect(self.server, rows)),
            ephemeral=True,
        )

    @discord.ui.button(label="Delete Zone", style=discord.ButtonStyle.danger, row=0)
    async def delete_btn(self, interaction: discord.Interaction, _b: discord.ui.Button) -> None:
        rows = await self._rows_or_reply(interaction)
        if not rows:
            return
        await interaction.followup.send(
            "Select zone to delete",
            view=_SingleSelectView(ZoneDeleteSelect(self.server, rows)),
            ephemeral=True,
        )

    @discord.ui.button(label="Refresh", style=discord.ButtonStyle.secondary, row=0)
    async def refresh_btn(self, interaction: discord.Interaction, _b: discord.ui.Button) -> None:
        await interaction.response.defer()
        await self._show(interaction)


class ZonesMenuButton(discord.ui.Button):
    """Server-menu entry point into the zones screen."""

    def __init__(self, server: str) -> None:
        super().__init__(
            label="Zones",
            style=discord.ButtonStyle.primary,
            custom_id=f"oao:menu:zones:{server}",
        )
        self.server = server

    async def callback(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        rows = await fetch_zones(self.server, use_cache=False)
        await interaction.edit_original_response(
            content=None, embed=zones_embed(self.server, rows), view=ZonesView(self.server, rows)
        )


class ZonesCog(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(ZonesCog(bot))
