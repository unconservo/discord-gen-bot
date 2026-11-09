"""Regression tests for the Ratholes cog — verifies lat/lon fields are
present in the modals and are forwarded to the PHP backend on submit."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from cogs.ratholes import AddRatholeModal, EditRatholeModal, _rathole_embed


# ---------------------------------------------------------------------------
# Modal schema
# ---------------------------------------------------------------------------
def test_add_modal_has_lat_lon_fields():
    m = AddRatholeModal(server="2491", zone_names=["North", "South"])
    labels = [getattr(c, "label", None) for c in m.children]
    assert "Rathole Name" in labels
    assert "Description" in labels
    assert "Latitude" in labels
    assert "Longitude" in labels
    assert len(m.children) == 5  # + zone dropdown


def test_edit_modal_has_lat_lon_fields():
    row = {
        "rathole_name": "Cave-A",
        "description": "west wall",
        "lat": "45.6",
        "lon": "72.1",
    }
    m = EditRatholeModal(server="2491", row=row, zone_names=["North", "South"])
    labels = [getattr(c, "label", None) for c in m.children]
    assert "Description" in labels
    assert "Latitude" in labels
    assert "Longitude" in labels
    # Pre-fill values from the existing row.
    lat_field = next(c for c in m.children if getattr(c, "label", None) == "Latitude")
    lon_field = next(c for c in m.children if getattr(c, "label", None) == "Longitude")
    assert lat_field.default == "45.6"
    assert lon_field.default == "72.1"


# ---------------------------------------------------------------------------
# Submit forwards lat/lon to the PHP backend
# ---------------------------------------------------------------------------
def _fake_interaction():
    """Minimal stand-in for discord.Interaction used inside on_submit."""
    interaction = SimpleNamespace()
    interaction.response = SimpleNamespace(defer=AsyncMock())
    interaction.followup = SimpleNamespace(send=AsyncMock())
    interaction.user = SimpleNamespace(id=1, name="tester")
    interaction.channel_id = 42
    interaction.client = SimpleNamespace()
    return interaction


def _set_text_input(modal, label, value):
    field = next(c for c in modal.children if getattr(c, "label", None) == label)
    field._value = value  # discord.py TextInput reads .value from ._value


@pytest.mark.asyncio
async def test_add_submit_sends_lat_lon_to_api():
    modal = AddRatholeModal(server="2491", zone_names=["North", "South"])
    _set_text_input(modal, "Rathole Name", "Cave-A")
    _set_text_input(modal, "Description", "west wall")
    _set_text_input(modal, "Latitude", "45.6")
    _set_text_input(modal, "Longitude", "72.1")
    modal.zone._values = ["South"]

    with patch("cogs.ratholes.api_client") as fake_client, patch(
        "cogs.ratholes._wait_for_image_and_upload", new=AsyncMock()
    ):
        fake_client.get = AsyncMock(return_value={"ok": True})
        await modal.on_submit(_fake_interaction())
        fake_client.get.assert_awaited_once()
        _, kwargs = fake_client.get.call_args
        # Second positional arg is the params dict.
        params = fake_client.get.call_args.args[1]
        assert params["lat"] == "45.6"
        assert params["lon"] == "72.1"
        assert params["rathole_name"] == "Cave-A"
        assert params["zone"] == "South"


@pytest.mark.asyncio
async def test_edit_submit_sends_lat_lon_to_api():
    row = {
        "rathole_name": "Cave-A",
        "description": "old",
        "lat": "10",
        "lon": "20",
    }
    modal = EditRatholeModal(server="2491", row=row, zone_names=["North", "South"])
    _set_text_input(modal, "Description", "new desc")
    _set_text_input(modal, "Latitude", "11.1")
    _set_text_input(modal, "Longitude", "22.2")

    with patch("cogs.ratholes.api_client") as fake_client:
        fake_client.get = AsyncMock(return_value={"ok": True})
        await modal.on_submit(_fake_interaction())
        params = fake_client.get.call_args.args[1]
        assert params["lat"] == "11.1"
        assert params["lon"] == "22.2"
        assert params["description"] == "new desc"


# ---------------------------------------------------------------------------
# Embed rendering
# ---------------------------------------------------------------------------
def test_embed_shows_coordinates_when_present():
    embed = _rathole_embed(
        {"rathole_name": "Cave-A", "description": "x", "lat": "45.6", "lon": "72.1"},
        index=0,
        total=1,
        server="2491",
    )
    coord_field = next(
        (f for f in embed.fields if f.name == "Coordinates"), None
    )
    assert coord_field is not None
    assert "45.6" in coord_field.value
    assert "72.1" in coord_field.value


def test_embed_always_shows_coordinates_section_with_placeholder_when_empty():
    """Regression: user reported the coords line was missing entirely; it must
    always render (with a placeholder) so users can distinguish 'not entered'
    from 'field is broken'."""
    for missing_row in (
        {"rathole_name": "Cave-A", "description": "x"},  # keys absent
        {"rathole_name": "Cave-A", "description": "x", "lat": None, "lon": None},
        {"rathole_name": "Cave-A", "description": "x", "lat": "", "lon": ""},
    ):
        embed = _rathole_embed(missing_row, index=0, total=1, server="2491")
        coord_field = next(
            (f for f in embed.fields if f.name == "Coordinates"), None
        )
        assert coord_field is not None, f"missing on {missing_row}"
        assert "—" in coord_field.value


def test_embed_shows_zero_coordinates():
    """Regression: '0' is a valid coordinate (equator / prime meridian) and
    must not be hidden."""
    embed = _rathole_embed(
        {"rathole_name": "Cave-A", "description": "x", "lat": "0", "lon": "0"},
        index=0,
        total=1,
        server="2491",
    )
    coord_field = next(
        (f for f in embed.fields if f.name == "Coordinates"), None
    )
    assert coord_field is not None
    assert "0" in coord_field.value
    assert "—" not in coord_field.value
