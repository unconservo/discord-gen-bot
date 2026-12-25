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
        if not query.strip():
            await interaction.followup.send("Type something to search for.", ephemeral=True)
            return
        found = await search_all(query)
        await interaction.followup.send(embed=build_find_embed(query, found), ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(FindCog(bot))
