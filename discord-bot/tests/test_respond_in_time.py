"""Clicks must be acknowledged before slow backend calls (Discord 3s limit)."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest


def _i(order):
    async def defer(*a, **k):
        order.append("defer")
    return SimpleNamespace(
        response=SimpleNamespace(defer=defer, send_message=AsyncMock(), edit_message=AsyncMock()),
        followup=SimpleNamespace(send=AsyncMock()),
        edit_original_response=AsyncMock(),
        user=SimpleNamespace(id=1, name="t"),
        client=SimpleNamespace(),
    )


@pytest.mark.asyncio
async def test_search_tab_defers_and_keeps_filters_without_refetch():
    from cogs.generators import MainView, TabButton

    data = [{"name": "G1", "server": "2491", "subzone": "North", "days": 2}]
    view = MainView(data, 0, "dashboard", "2491", "North")
    btn = next(c for c in view.children if isinstance(c, TabButton) and c.tab == "search")
    order = []
    i = _i(order)
    with patch("cogs.generators.api_client") as fake:
        fake.get = AsyncMock()
        await btn.callback(i)
        fake.get.assert_not_awaited()
    assert order == ["defer"]
    new_view = i.edit_original_response.call_args.kwargs["view"]
    assert new_view.tab == "search"
    assert (new_view.server_filter, new_view.subzone_filter) == ("2491", "North")


@pytest.mark.asyncio
@pytest.mark.parametrize("path,fetch", [
    ("cogs.dinos:DeleteDinoFeedButton", "cogs.dinos.api_client"),
    ("cogs.spam_zones:DeleteZoneButton", "cogs.spam_zones.api_client"),
])
async def test_delete_buttons_defer_before_fetch(path, fetch):
    import importlib
    mod, cls = path.split(":")
    order = []
    i = _i(order)

    async def get(*a, **k):
        order.append("fetch")
        return []

    with patch(fetch) as fake:
        fake.get = get
        await getattr(importlib.import_module(mod), cls)("2491").callback(i)
    assert order == ["defer", "fetch"]
    i.followup.send.assert_awaited()
