"""Regression tests for the TP Check cog."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from cogs.tp_check import (
    AddTPModal,
    EditTPModal,
    SearchTPModal,
    _match,
    _search_results_embed,
    _tp_embed,
    _empty_embed,
)


def test_match_is_case_insensitive_substring_across_fields():
    row = {"tp_name": "North Base", "category": "PvP", "description": "Sniper spot"}
    assert _match(row, "north")
    assert _match(row, "NORTH")
    assert _match(row, "pvp")
    assert _match(row, "sniper")
    assert not _match(row, "farming")
    assert _match(row, "")  # empty query matches everything


def test_empty_embed_when_no_tps():
    e = _empty_embed("2491")
    assert "2491" in e.title
    assert "Add TP" in e.description


def test_tp_embed_shows_category_and_description():
    row = {"tp_name": "North Base", "category": "PvP", "description": "sniper spot"}
    e = _tp_embed(row, 0, 1, "2491")
    field_names = [f.name for f in e.fields]
    assert "Category" in field_names
    cat = next(f for f in e.fields if f.name == "Category")
    assert cat.value == "PvP"
    assert "sniper spot" in e.description
    assert "2491" in e.footer.text


def test_search_results_embed_lists_matches():
    rows = [
        {"tp_name": "Alpha", "category": "Base", "description": "safe"},
        {"tp_name": "Bravo", "category": "PvP", "description": "hot"},
    ]
    e = _search_results_embed("2491", "base", rows)
    combined = " ".join(f.value + " " + f.name for f in e.fields)
    assert "Alpha" in combined and "Bravo" in combined
    assert "2" in e.description  # "Matches: **2**"


def test_search_results_embed_shows_no_matches_message():
    e = _search_results_embed("2491", "xyz", [])
    combined = " ".join(f.value for f in e.fields)
    assert "No matches" in [f.name for f in e.fields]


def _set(modal, label, value):
    field = next(c for c in modal.children if getattr(c, "label", None) == label)
    field._value = value


def _fake_interaction():
    return SimpleNamespace(
        response=SimpleNamespace(defer=AsyncMock()),
        followup=SimpleNamespace(send=AsyncMock()),
        user=SimpleNamespace(id=1, name="tester"),
        client=SimpleNamespace(),
    )


@pytest.mark.asyncio
async def test_add_modal_submits_all_fields_to_api():
    modal = AddTPModal(server="2491", zone_names=["North", "South"])
    _set(modal, "TP Name", "North Base")
    _set(modal, "Category", "PvP")
    _set(modal, "Description", "sniper spot")
    modal.zone._values = ["North"]

    with patch("cogs.tp_check.api_client") as fake:
        fake.get = AsyncMock(return_value={"ok": True})
        await modal.on_submit(_fake_interaction())
        params = fake.get.call_args.args[1]
        assert params["tp_name"] == "North Base"
        assert params["category"] == "PvP"
        assert params["description"] == "sniper spot"
        assert params["server"] == "2491"
        assert params["zone"] == "North"


@pytest.mark.asyncio
async def test_edit_modal_prefills_and_submits():
    row = {"tp_name": "North Base", "category": "PvP", "description": "old"}
    modal = EditTPModal(server="2491", row=row, zone_names=["North", "South"])
    # Pre-fill values
    cat = next(c for c in modal.children if getattr(c, "label", None) == "Category")
    desc = next(c for c in modal.children if getattr(c, "label", None) == "Description")
    assert cat.default == "PvP"
    assert desc.default == "old"

    _set(modal, "Category", "Base")
    _set(modal, "Description", "new")

    with patch("cogs.tp_check.api_client") as fake:
        fake.get = AsyncMock(return_value={"ok": True})
        await modal.on_submit(_fake_interaction())
        params = fake.get.call_args.args[1]
        assert params["tp_name"] == "North Base"
        assert params["category"] == "Base"
        assert params["description"] == "new"


@pytest.mark.asyncio
async def test_search_modal_filters_rows_and_sends_embed():
    modal = SearchTPModal(server="2491")
    _set(modal, "Search term", "pvp")

    rows = [
        {"tp_name": "Alpha", "category": "Base", "description": "safe"},
        {"tp_name": "Bravo", "category": "PvP", "description": "hot"},
        {"tp_name": "Charlie", "category": "PvP", "description": "mid"},
    ]
    with patch("cogs.tp_check._fetch_tps", new=AsyncMock(return_value=rows)):
        interaction = _fake_interaction()
        await modal.on_submit(interaction)

    interaction.followup.send.assert_awaited_once()
    embed = interaction.followup.send.call_args.kwargs["embed"]
    assert "pvp" in embed.description.lower()
    # 2 matches (Bravo + Charlie), Alpha excluded
    assert "2" in embed.description
