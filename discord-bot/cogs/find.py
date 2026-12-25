"""/oao_find — one search across every server and record type."""

from __future__ import annotations

import asyncio
import logging
from typing import Dict, List, Tuple

import discord
from discord import app_commands
from discord.ext import commands

from api_client import api_client
from config import API_DINO_FEED, API_GET, API_RATHOLES, API_SPAM_ZONES, API_TP_CHECK, SERVERS

log = logging.getLogger(__name__)

MAX_PER_SECTION = 10
_CONCURRENCY = 6

# section title -> (endpoint, name field, fields searched)
SOURCES: Dict[str, Tuple[str, str, Tuple[str, ...]]] = {
    "TP Checks": (API_TP_CHECK, "tp_name", ("tp_name", "category", "zone", "description")),
    "Ratholes": (API_RATHOLES, "rathole_name", ("rathole_name", "zone", "description")),
    "Spam Zones": (API_SPAM_ZONES, "zone_name", ("zone_name", "description")),
    "Dino Feed": (API_DINO_FEED, "tp_name", ("tp_name", "zone")),
}


def matches(row: dict, fields: Tuple[str, ...], query: str) -> bool:
    q = query.strip().lower()
    return bool(q) and any(q in str(row.get(f) or "").lower() for f in fields)


async def _rows(sem: asyncio.Semaphore, url: str, params: dict) -> List[dict]:
    async with sem:
        try:
            data = await api_client.get(url, params)
        except Exception:  # noqa: BLE001
            log.exception("oao_find fetch failed: %s %s", url, params)
            return []
    return [r for r in data if isinstance(r, dict)] if isinstance(data, list) else []


async def search_all(query: str) -> Dict[str, List[Tuple[str, dict]]]:
    """Return {section: [(server, row), ...]} for every match."""
    sem = asyncio.Semaphore(_CONCURRENCY)
    jobs: List[Tuple[str, str, asyncio.Future]] = []
    for section, (url, _name, _fields) in SOURCES.items():
        for server in SERVERS:
            jobs.append((section, server, _rows(sem, url, {"server": server})))
    gen_task = _rows(sem, API_GET, {})
    results = await asyncio.gather(gen_task, *(j[2] for j in jobs))

    out: Dict[str, List[Tuple[str, dict]]] = {"Generators": []}
    for g in results[0]:
        if matches(g, ("name", "subzone"), query):
            out["Generators"].append((str(g.get("server", "?")), g))
    for (section, server, _), rows in zip(jobs, results[1:]):
        fields = SOURCES[section][2]
        out.setdefault(section, []).extend((server, r) for r in rows if matches(r, fields, query))
    return out


_ZONE_KEY: Dict[str, str] = {"Generators": "subzone", "Spam Zones": ""}
_NAME_KEY: Dict[str, str] = {"Generators": "name", **{k: v[1] for k, v in SOURCES.items()}}


def _line(section: str, server: str, row: dict) -> str:
    name = row.get(_NAME_KEY[section]) or "?"
    zone_key = _ZONE_KEY.get(section, "zone")
    zone = row.get(zone_key) if zone_key else None
    return f"`{server}` · **{name}**" + (f" · {zone}" if zone else "")


def build_find_embed(query: str, found: Dict[str, List[Tuple[str, dict]]]) -> discord.Embed:
    total = sum(len(v) for v in found.values())
    embed = discord.Embed(
        title=f'Search: "{query[:200]}"',
        description=f"{total} match(es) across all servers" if total else "No matches found.",
        color=0x3498DB if total else 0x95A5A6,
    )
    for section, hits in found.items():
        if not hits:
            continue
        lines = [_line(section, s, r) for s, r in hits[:MAX_PER_SECTION]]
        if len(hits) > MAX_PER_SECTION:
            lines.append(f"...and {len(hits) - MAX_PER_SECTION} more")
        embed.add_field(name=f"{section} ({len(hits)})", value="\n".join(lines)[:1024], inline=False)
    return embed


# =========================================================================
# RESULT PICKER — selecting a hit opens that item's normal screen
# =========================================================================
_TAG = {"Generators": "Gen", "TP Checks": "TP", "Ratholes": "Rathole",
        "Spam Zones": "Spam", "Dino Feed": "Dino Feed"}


def flatten(found: Dict[str, List[Tuple[str, dict]]]) -> List[Tuple[str, str, dict]]:
    return [(section, server, row) for section, hits in found.items() for server, row in hits]


def hit_option(i: int, section: str, server: str, row: dict) -> discord.SelectOption:
    name = str(row.get(_NAME_KEY[section]) or "?")
    zone_key = _ZONE_KEY.get(section, "zone")
    zone = row.get(zone_key) if zone_key else None
    desc = f"Server {server}" + (f" · {zone}" if zone else "")
    return discord.SelectOption(
        label=f"[{_TAG[section]}] {name}"[:100], value=str(i), description=desc[:100]
    )


async def open_hit(interaction: discord.Interaction, section: str, server: str, row: dict,
                   generators: List[dict]) -> None:
    """Follow the item's normal path. Interaction must already be deferred."""
    send = interaction.followup.send
    name = row.get(_NAME_KEY[section])
    if section == "Generators":
        from cogs.generators import _action_view, _gen_summary

        await send(_gen_summary(generators, name), view=_action_view(generators, name), ephemeral=True)
    elif section == "TP Checks":
        from cogs.tp_check import TPCheckView, _fetch_tps, _tp_embed

        rows = await _fetch_tps(server)
        idx = next((i for i, r in enumerate(rows) if r.get("tp_name") == name), None)
        if idx is None:
            await send("That TP couldn't be loaded - it may have been deleted.", ephemeral=True)
            return
        await send(embed=_tp_embed(rows[idx], idx, len(rows), server),
                   view=TPCheckView(server, rows, idx), ephemeral=True)
    elif section == "Ratholes":
        from cogs.ratholes import RatholeView, _fetch_ratholes

        rows = await _fetch_ratholes(server)
        idx = next((i for i, r in enumerate(rows) if r.get("rathole_name") == name), None)
        if idx is None:
            await send("That rathole couldn't be loaded - it may have been deleted.", ephemeral=True)
            return
        view = RatholeView(server, rows, page=idx)
        await send(embed=view.current_embed(), view=view, ephemeral=True)
    elif section == "Dino Feed":
        from cogs.dinos import DinoFeedView

        embed = discord.Embed(title=f"Dino Feed TP: {name}", color=0x00FF99)
        embed.add_field(name="Server", value=server, inline=True)
        embed.add_field(name="Zone", value=row.get("zone") or "—", inline=True)
        await send(embed=embed, view=DinoFeedView(server), ephemeral=True)
    else:
        from cogs.spam_zones import SpamView

        embed = discord.Embed(title=f"Spam Zone: {name}", color=0xFF9900,
                              description=row.get("description") or "No Description")
        embed.add_field(name="Server", value=server, inline=True)
        await send(embed=embed, view=SpamView(server), ephemeral=True)


class HitSelect(discord.ui.Select):
    def __init__(self, hits: List[Tuple[str, str, dict]], generators: List[dict]) -> None:
        self.hits = hits[:25]
        self.generators = generators
        super().__init__(
            placeholder="Open a result...",
            options=[hit_option(i, *h) for i, h in enumerate(self.hits)],
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        section, server, row = self.hits[int(self.values[0])]
        try:
            await open_hit(interaction, section, server, row, self.generators)
        except Exception as e:  # noqa: BLE001 - always answer the user
            log.exception("open_hit failed: %s", e)
            await interaction.followup.send("Couldn't open that item - please try again.", ephemeral=True)


class HitView(discord.ui.View):
    def __init__(self, hits: List[Tuple[str, str, dict]], generators: List[dict]) -> None:
        super().__init__(timeout=900)
        self.add_item(HitSelect(hits, generators))


async def run_find(interaction: discord.Interaction, query: str) -> None:
    """Shared by /oao_find and the Find button. Interaction must be deferred."""
    if not query.strip():
        await interaction.followup.send("Type something to search for.", ephemeral=True)
        return
    found = await search_all(query)
    hits = flatten(found)
    gens = [r for _, r in found.get("Generators", [])]
    embed = build_find_embed(query, found)
    if len(hits) > 25:
        embed.set_footer(text="Dropdown shows the first 25 - type more of the name to narrow it down.")
    kwargs = {"view": HitView(hits, gens)} if hits else {}
    await interaction.followup.send(embed=embed, ephemeral=True, **kwargs)


class FindModal(discord.ui.Modal, title="Search everything"):
    query = discord.ui.TextInput(label="Part of a name or zone", max_length=100)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        await run_find(interaction, self.query.value)


class FindButton(discord.ui.Button):
    """Persistent 'Find' button on the server-selection home screen."""

    def __init__(self) -> None:
        super().__init__(label="Find", style=discord.ButtonStyle.success, custom_id="oao:nav:find")

    async def callback(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(FindModal())


class FindCog(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @app_commands.command(
        name="oao_find",
        description="Search generators, TPs, ratholes, spam zones and dino feed on every server.",
    )
    @app_commands.describe(query="Name, zone, category or description text to look for")
    async def oao_find(self, interaction: discord.Interaction, query: str) -> None:
        await interaction.response.defer(ephemeral=True)
        await run_find(interaction, query)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(FindCog(bot))
