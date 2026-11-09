"""TP Check cog — per-server named teleport locations with search.

Fields per TP:
    * tp_name    (required, unique per server)
    * category   (required, free text — e.g. "Base", "PvP", "Farming")
    * description
    * server, created_by, updated_at (metadata)

UX (mirrors the ratholes flow):
    Server menu -> "TP Check" -> TPCheckView with:
        Add / Edit / Delete / Search / Refresh / Back
    * Add    -> modal (tp_name, category, description)
    * Edit   -> select existing -> modal pre-filled
    * Delete -> select existing -> deleted
    * Search -> modal with query -> ephemeral list of matches (loose substring
                on tp_name / category / description)
"""

from __future__ import annotations

import logging
from typing import List, Optional

import discord
from discord.ext import commands

from api_client import api_client
from cogs import zones
from config import (
    API_ADD_TP_CHECK,
    API_DELETE_TP_CHECK,
    API_TP_CHECK,
    API_UPDATE_TP_CHECK,
)

log = logging.getLogger(__name__)


# =========================================================================
# HELPERS
# =========================================================================
async def _fetch_tps(server: str) -> List[dict]:
    data = await api_client.get(API_TP_CHECK, {"server": server})
    return data if isinstance(data, list) else []


def _match(row: dict, query: str) -> bool:
    q = query.strip().lower()
    if not q:
        return True
    haystack = " ".join(
        str(row.get(k, "") or "").lower()
        for k in ("tp_name", "category", "zone", "description")
    )
    return q in haystack


def _tp_embed(row: dict, index: int, total: int, server: str) -> discord.Embed:
    embed = discord.Embed(
        title=f"TP: {row.get('tp_name', 'Unnamed')}",
        description=row.get("description") or "*No description*",
        color=0x1ABC9C,
    )
    embed.add_field(
        name="Category", value=row.get("category") or "—", inline=True
    )
    embed.add_field(name="Zone", value=row.get("zone") or "—", inline=True)
    if row.get("created_by"):
        embed.add_field(name="Added by", value=str(row["created_by"]), inline=True)
    embed.set_footer(text=f"Server {server}  |  {index + 1} / {total}")
    return embed


def _empty_embed(server: str) -> discord.Embed:
    return discord.Embed(
        title=f"TP Check - Server {server}",
        description="No TPs configured yet.\n\nClick **Add TP** to add one.",
        color=0x1ABC9C,
    )


def _search_results_embed(server: str, query: str, rows: List[dict]) -> discord.Embed:
    embed = discord.Embed(
        title=f"TP search on Server {server}",
        description=f"Query: `{query}`  •  Matches: **{len(rows)}**",
        color=0x1ABC9C,
    )
    if not rows:
        embed.add_field(name="No matches", value="Try a shorter or different term.", inline=False)
        return embed
    for row in rows[:15]:
        embed.add_field(
            name=f"{row.get('category', '—')} · {row.get('tp_name', '?')} · {row.get('zone') or '—'}",
            value=(row.get("description") or "*(no description)*")[:200],
            inline=False,
        )
    if len(rows) > 15:
        embed.set_footer(text=f"Showing top 15 of {len(rows)} matches.")
    return embed


# =========================================================================
# MODALS
# =========================================================================
class AddTPModal(discord.ui.Modal, title="Add TP"):
    name = discord.ui.TextInput(label="TP Name", max_length=100)
    category = discord.ui.TextInput(
        label="Category", max_length=64, placeholder="e.g. Base, PvP, Farming"
    )
    description = discord.ui.TextInput(
        label="Description",
        style=discord.TextStyle.paragraph,
        required=False,
        max_length=1000,
    )

    def __init__(self, server: str, zone_names: List[str]) -> None:
        super().__init__()
        self.server = server
        self.zone = zones.zone_select(zone_names)
        self.add_item(zones.zone_label(self.zone))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        await api_client.get(
            API_ADD_TP_CHECK,
            {
                "server": self.server,
                "tp_name": self.name.value,
                "zone": zones.selected(self.zone),
                "category": self.category.value,
                "description": self.description.value,
                "created_by": interaction.user.name,
            },
        )
        logger = getattr(interaction.client, "log_action", None)
        if logger:
            await logger(interaction.user, "TP_ADD", self.name.value, self.server)
        await interaction.followup.send(
            f"TP **{self.name.value}** added.", ephemeral=True
        )


class EditTPModal(discord.ui.Modal, title="Edit TP"):
    category = discord.ui.TextInput(label="Category", max_length=64)
    description = discord.ui.TextInput(
        label="Description",
        style=discord.TextStyle.paragraph,
        required=False,
        max_length=1000,
    )

    def __init__(self, server: str, row: dict, zone_names: List[str]) -> None:
        super().__init__()
        self.server = server
        self.tp_name = row.get("tp_name", "")
        self.zone = zones.zone_select(zone_names, row.get("zone"))
        self.add_item(zones.zone_label(self.zone))
        self.category.default = row.get("category", "")
        self.description.default = row.get("description", "")

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        await api_client.get(
            API_UPDATE_TP_CHECK,
            {
                "server": self.server,
                "tp_name": self.tp_name,
                "zone": zones.selected(self.zone),
                "category": self.category.value,
                "description": self.description.value,
            },
        )
        await interaction.followup.send(
            f"TP **{self.tp_name}** updated.", ephemeral=True
        )


class SearchTPModal(discord.ui.Modal, title="Search TPs"):
    query = discord.ui.TextInput(
        label="Search term",
        placeholder="Matches on name, category, or description",
        max_length=100,
    )

    def __init__(self, server: str) -> None:
        super().__init__()
        self.server = server

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        all_rows = await _fetch_tps(self.server)
        matches = [r for r in all_rows if _match(r, self.query.value)]
        await interaction.followup.send(
            embed=_search_results_embed(self.server, self.query.value, matches),
            ephemeral=True,
        )


# =========================================================================
# VIEW (buttons)
# =========================================================================
class TPCheckView(discord.ui.View):
    def __init__(self, server: str, rows: List[dict], index: int = 0) -> None:
        super().__init__(timeout=None)
        self.server = server
        self.rows = rows
        self.index = index if rows else 0

    async def _refresh(self, interaction: discord.Interaction) -> None:
        self.rows = await _fetch_tps(self.server)
        self.index = max(0, min(self.index, len(self.rows) - 1)) if self.rows else 0
        embed = (
            _tp_embed(self.rows[self.index], self.index, len(self.rows), self.server)
            if self.rows
            else _empty_embed(self.server)
        )
        await interaction.edit_original_response(embed=embed, view=self)

    @discord.ui.button(label="Prev", style=discord.ButtonStyle.secondary, row=0)
    async def prev_btn(self, interaction: discord.Interaction, _button: discord.ui.Button) -> None:
        if self.rows:
            self.index = (self.index - 1) % len(self.rows)
        await interaction.response.defer()
        await self._refresh(interaction)

    @discord.ui.button(label="Next", style=discord.ButtonStyle.secondary, row=0)
    async def next_btn(self, interaction: discord.Interaction, _button: discord.ui.Button) -> None:
        if self.rows:
            self.index = (self.index + 1) % len(self.rows)
        await interaction.response.defer()
        await self._refresh(interaction)

    @discord.ui.button(label="Add TP", style=discord.ButtonStyle.success, row=1)
    async def add_btn(self, interaction: discord.Interaction, _button: discord.ui.Button) -> None:
        names = await zones.require_zone_names(interaction, self.server)
        if names is None:
            return
        await interaction.response.send_modal(AddTPModal(self.server, names))

    @discord.ui.button(label="Edit TP", style=discord.ButtonStyle.primary, row=1)
    async def edit_btn(self, interaction: discord.Interaction, _button: discord.ui.Button) -> None:
        if not self.rows:
            await interaction.response.send_message("Nothing to edit.", ephemeral=True)
            return
        names = await zones.require_zone_names(interaction, self.server)
        if names is None:
            return
        await interaction.response.send_modal(
            EditTPModal(self.server, self.rows[self.index], names)
        )

    @discord.ui.button(label="Delete TP", style=discord.ButtonStyle.danger, row=1)
    async def delete_btn(self, interaction: discord.Interaction, _button: discord.ui.Button) -> None:
        if not self.rows:
            await interaction.response.send_message("Nothing to delete.", ephemeral=True)
            return
        row = self.rows[self.index]
        await interaction.response.defer()
        await api_client.get(
            API_DELETE_TP_CHECK,
            {"server": self.server, "tp_name": row.get("tp_name", "")},
        )
        await self._refresh(interaction)

    @discord.ui.button(label="Search", style=discord.ButtonStyle.primary, row=2)
    async def search_btn(self, interaction: discord.Interaction, _button: discord.ui.Button) -> None:
        await interaction.response.send_modal(SearchTPModal(self.server))

    @discord.ui.button(label="Refresh", style=discord.ButtonStyle.secondary, row=2)
    async def refresh_btn(self, interaction: discord.Interaction, _button: discord.ui.Button) -> None:
        await interaction.response.defer()
        await self._refresh(interaction)

    @discord.ui.button(label="Back", style=discord.ButtonStyle.secondary, row=2)
    async def back_btn(self, interaction: discord.Interaction, _button: discord.ui.Button) -> None:
        from cogs.dashboard import ServerMenuView

        await interaction.response.defer()
        await interaction.edit_original_response(
            content=f"Server {self.server} menu",
            embed=None,
            view=ServerMenuView(self.server),
        )


# =========================================================================
# ENTRY BUTTON (used by ServerMenuView)
# =========================================================================
class TPCheckMenuButton(discord.ui.Button):
    def __init__(self, server: str) -> None:
        super().__init__(
            label="TP Check",
            style=discord.ButtonStyle.primary,
            custom_id=f"oao:tp:{server}",
        )
        self.server = server

    async def callback(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        rows = await _fetch_tps(self.server)
        embed = (
            _tp_embed(rows[0], 0, len(rows), self.server) if rows else _empty_embed(self.server)
        )
        await interaction.edit_original_response(
            content=None, embed=embed, view=TPCheckView(self.server, rows)
        )


# =========================================================================
# COG
# =========================================================================
class TPCheckCog(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(TPCheckCog(bot))
