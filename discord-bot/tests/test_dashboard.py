"""Regression: server status embed must include a Ratholes count section."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from cogs.dashboard import ServerButton
from config import API_RATHOLES, API_SERVER_SUMMARY


def _fake_interaction():
    interaction = SimpleNamespace()
    interaction.response = SimpleNamespace(defer=AsyncMock())
    interaction.edit_original_response = AsyncMock()
    interaction.user = SimpleNamespace(id=1, name="tester")
    return interaction


@pytest.mark.asyncio
async def test_server_status_embed_includes_ratholes_count():
    """User reported the Server X Status card is missing a Ratholes line."""
    btn = ServerButton(server="2491")
    interaction = _fake_interaction()

    async def fake_get(url, params=None):
        if url == API_SERVER_SUMMARY:
            return {
                "generators": 131,
                "critical": 0,
                "low": 0,
                "healthy": 131,
                "dino_feed": 1,
                "spam_zones": 1,
            }
        if url == API_RATHOLES:
            return [
                {"rathole_name": "A"},
                {"rathole_name": "B"},
                {"rathole_name": "C"},
            ]
        return []

    with patch("cogs.dashboard.api_client") as fake_client:
        fake_client.get = AsyncMock(side_effect=fake_get)
        await btn.callback(interaction)

    kwargs = interaction.edit_original_response.call_args.kwargs
    embed = kwargs["embed"]
    field_names = [f.name for f in embed.fields]
    assert "Ratholes" in field_names
    ratholes_field = next(f for f in embed.fields if f.name == "Ratholes")
    assert "3" in ratholes_field.value


@pytest.mark.asyncio
async def test_server_status_embed_ratholes_zero_when_none():
    btn = ServerButton(server="2491")
    interaction = _fake_interaction()

    async def fake_get(url, params=None):
        if url == API_SERVER_SUMMARY:
            return {}  # dict but empty — backend still reachable
        return []

    with patch("cogs.dashboard.api_client") as fake_client:
        fake_client.get = AsyncMock(side_effect=fake_get)
        await btn.callback(interaction)

    kwargs = interaction.edit_original_response.call_args.kwargs
    embed = kwargs["embed"]
    ratholes_field = next(f for f in embed.fields if f.name == "Ratholes")
    assert "0" in ratholes_field.value


@pytest.mark.asyncio
async def test_server_status_shows_backend_down_message_when_all_calls_fail():
    """Regression: when both API calls return None (backend timing out),
    show a friendly warning instead of a card full of zeros."""
    btn = ServerButton(server="2491")
    interaction = _fake_interaction()

    with patch("cogs.dashboard.api_client") as fake_client:
        fake_client.get = AsyncMock(return_value=None)
        await btn.callback(interaction)

    kwargs = interaction.edit_original_response.call_args.kwargs
    assert kwargs.get("embed") is None
    assert "unreachable" in kwargs.get("content", "").lower()
