"""Review-agent tests for Zones: views, buttons, serialization, edge cases."""

from __future__ import annotations

import asyncio
import subprocess
import sys
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from cogs import zones

ZONES = [{"id": 2, "server": "2491", "zone_name": "South"}, {"id": 1, "server": "2491", "zone_name": "North"}]


@pytest.fixture(autouse=True)
def _clear_cache():
    zones._cache.clear()
    zones._inflight.clear()
    yield
    zones._cache.clear()
    zones._inflight.clear()


def _i():
    return SimpleNamespace(
        response=SimpleNamespace(defer=AsyncMock(), send_message=AsyncMock(), send_modal=AsyncMock()),
        followup=SimpleNamespace(send=AsyncMock()),
        edit_original_response=AsyncMock(),
        user=SimpleNamespace(id=1, name="tester"),
        channel_id=42,
        client=SimpleNamespace(),
    )


# --- import order / circular imports
@pytest.mark.parametrize("mod", ["cogs.zones", "cogs.generators", "cogs.dinos", "cogs.spam_zones",
                                 "cogs.ratholes", "cogs.tp_check", "cogs.dashboard"])
def test_fresh_import_no_cycle(mod):
    r = subprocess.run([sys.executable, "-c", f"import {mod}"], capture_output=True, text=True,
                       cwd="/app/discord-bot")
    assert r.returncode == 0, r.stderr


# --- cache TTL
@pytest.mark.asyncio
async def test_cache_expires_after_ttl():
    with patch("cogs.zones.api_client") as fake:
        fake.get = AsyncMock(return_value=list(ZONES))
        await zones.fetch_zones("2491")
        ts, rows = zones._cache["2491"]
        zones._cache["2491"] = (ts - zones.CACHE_TTL_SECONDS - 1, rows)
        await zones.fetch_zones("2491")
        assert fake.get.await_count == 2


@pytest.mark.asyncio
async def test_use_cache_false_refetches():
    with patch("cogs.zones.api_client") as fake:
        fake.get = AsyncMock(return_value=list(ZONES))
        await zones.fetch_zones("2491")
        await zones.fetch_zones("2491", use_cache=False)
        assert fake.get.await_count == 2


@pytest.mark.asyncio
async def test_failed_fetch_result_is_cached_for_ttl():
    """api_client returns [] on failure -> cached as 'no zones' for 10 min (documents behaviour)."""
    with patch("cogs.zones.api_client") as fake:
        fake.get = AsyncMock(side_effect=[[], list(ZONES)])
        i = _i()
        assert await zones.require_zone_names(i, "2491") is None
        i2 = _i()
        names = await zones.require_zone_names(i2, "2491")
    # Expected-good behaviour: empty result should not be cached so second click works.
    assert names == ["North", "South"], "empty/failed zone fetch is cached for CACHE_TTL_SECONDS"


@pytest.mark.asyncio
async def test_require_zone_names_backend_exception_responds():
    """If api_client.get raises unexpectedly, interaction is left unresponded."""
    i = _i()
    with patch("cogs.zones.api_client") as fake:
        fake.get = AsyncMock(side_effect=RuntimeError("boom"))
        try:
            await zones.require_zone_names(i, "2491")
        except RuntimeError:
            pass
    assert i.response.send_message.await_count == 1
    assert "Couldn't load zones" in i.response.send_message.call_args.args[0]


# --- ZonesView buttons
@pytest.mark.asyncio
async def test_zones_view_buttons():
    with patch("cogs.zones.api_client") as fake:
        fake.get = AsyncMock(return_value=list(ZONES))
        v = zones.ZonesView("2491", ZONES)
        labels = [getattr(c, "label", None) for c in v.children]
        assert {"Add Zone", "Edit Zone", "Delete Zone", "Refresh"} <= set(labels)
        i = _i()
        await v.add_btn.callback(i)
        assert isinstance(i.response.send_modal.call_args.args[0], zones.ZoneAddModal)
        i = _i()
        await v.edit_btn.callback(i)
        view = i.followup.send.call_args.kwargs["view"]
        assert isinstance(view.children[0], zones.ZoneEditSelect)
        i = _i()
        await v.delete_btn.callback(i)
        view = i.followup.send.call_args.kwargs["view"]
        assert isinstance(view.children[0], zones.ZoneDeleteSelect)
        i = _i()
        await v.refresh_btn.callback(i)
        i.response.defer.assert_awaited()
        assert i.edit_original_response.await_count == 1


@pytest.mark.asyncio
async def test_zones_view_edit_empty_replies():
    with patch("cogs.zones.api_client") as fake:
        fake.get = AsyncMock(return_value=[])
        v = zones.ZonesView("2491", [])
        i = _i()
        await v.edit_btn.callback(i)
        assert i.followup.send.await_count == 1
        assert "No zones" in i.followup.send.call_args.args[0]


@pytest.mark.asyncio
async def test_zone_edit_select_opens_rename_modal():
    s = zones.ZoneEditSelect("2491", ZONES)
    s._values = ["2"]
    i = _i()
    await s.callback(i)
    m = i.response.send_modal.call_args.args[0]
    assert isinstance(m, zones.ZoneRenameModal) and m.zone_id == 2 and m.zone_name.default == "South"


@pytest.mark.asyncio
async def test_zones_menu_button_renders():
    b = zones.ZonesMenuButton("2491")
    assert b.custom_id == "oao:menu:zones:2491"
    with patch("cogs.zones.api_client") as fake:
        fake.get = AsyncMock(return_value=list(ZONES))
        i = _i()
        await b.callback(i)
    kw = i.edit_original_response.call_args.kwargs
    assert isinstance(kw["view"], zones.ZonesView)
    assert "North" in kw["embed"].description


@pytest.mark.asyncio
async def test_crud_calls_log_action():
    i = _i()
    i.client = SimpleNamespace(log_action=AsyncMock())
    m = zones.ZoneAddModal("2491")
    m.zone_name._value = "East"
    with patch("cogs.zones.api_client") as fake:
        fake.get = AsyncMock(return_value={"ok": True})
        await m.on_submit(i)
    i.client.log_action.assert_awaited()


# --- serialization of every zone modal
def test_every_zone_modal_serializes():
    from cogs.dinos import AddDinoFeedModal, EditDinoFeedModal
    from cogs.generators import AddModal, SubzoneModal
    from cogs.ratholes import AddRatholeModal, EditRatholeModal
    from cogs.spam_zones import AddZoneModal, EditZoneModal
    from cogs.tp_check import AddTPModal, EditTPModal

    n = ["North", "South"]
    mods = [
        AddModal("2491", n), SubzoneModal("G", n, "North"),
        AddDinoFeedModal("2491", n), EditDinoFeedModal(1, {"tp_name": "a", "zone": "North"}, n),
        AddZoneModal("2491", n), EditZoneModal(1, "North", "d", n),
        AddRatholeModal("2491", n), EditRatholeModal("2491", {"rathole_name": "c", "zone": "South"}, n),
        AddTPModal("2491", n), EditTPModal("2491", {"tp_name": "t", "zone": "North"}, n),
        zones.ZoneAddModal("2491"), zones.ZoneRenameModal("2491", ZONES[0]),
    ]
    for m in mods:
        d = m.to_dict()
        assert 1 <= len(d["components"]) <= 5, type(m).__name__
        assert len(d["title"]) <= 45


# --- buttons gate on zones before responding
@pytest.mark.asyncio
@pytest.mark.parametrize("path", [
    "cogs.dinos:AddDinoFeedButton", "cogs.dinos:EditDinoFeedButton",
    "cogs.spam_zones:AddZoneButton", "cogs.spam_zones:EditZoneButton",
    "cogs.ratholes:AddRatholeButton", "cogs.ratholes:EditRatholeButton",
])
async def test_buttons_block_without_zones(path):
    import importlib
    mod, cls = path.split(":")
    btn = getattr(importlib.import_module(mod), cls)("2491")
    i = _i()
    with patch("cogs.zones.api_client") as fake, patch(f"{mod}.api_client") as other:
        fake.get = AsyncMock(return_value=[])
        other.get = AsyncMock(return_value=[{"id": 1}])
        await btn.callback(i)
        other.get.assert_not_awaited()
    i.response.send_modal.assert_not_awaited()
    sender = i.followup.send if "Edit" in cls else i.response.send_message
    assert "add one first" in sender.call_args.args[0]


@pytest.mark.asyncio
async def test_action_view_subzone_without_server():
    from cogs.generators import ActionView
    v = ActionView("Gen1", None)
    i = _i()
    await v.subzone.callback(i)
    i.response.send_modal.assert_not_awaited()
    assert i.response.send_message.await_count == 1


@pytest.mark.asyncio
async def test_action_view_subzone_with_zones():
    from cogs.generators import ActionView, SubzoneModal, _server_of
    assert _server_of([{"name": "Gen1", "server": 2491}], "Gen1") == "2491"
    v = ActionView("Gen1", "2491")
    i = _i()
    with patch("cogs.zones.api_client") as fake:
        fake.get = AsyncMock(return_value=list(ZONES))
        await v.subzone.callback(i)
    assert isinstance(i.response.send_modal.call_args.args[0], SubzoneModal)


@pytest.mark.asyncio
async def test_add_server_select_opens_modal():
    from cogs.generators import AddModal, AddServerSelect
    s = AddServerSelect()
    s._values = [s.options[0].value]
    i = _i()
    with patch("cogs.zones.api_client") as fake:
        fake.get = AsyncMock(return_value=list(ZONES))
        await s.callback(i)
    m = i.response.send_modal.call_args.args[0]
    assert isinstance(m, AddModal) and m.server == s.options[0].value


@pytest.mark.asyncio
async def test_tp_edit_blocks_without_zones():
    from cogs.tp_check import EditTPModal, TPCheckView
    v = TPCheckView("2491", [{"id": 1, "tp_name": "TP", "zone": "North"}])
    for btn in (v.add_btn, v.edit_btn):
        i = _i()
        with patch("cogs.zones.api_client") as fake:
            fake.get = AsyncMock(return_value=[])
            await btn.callback(i)
        i.response.send_modal.assert_not_awaited()
        assert "add one first" in i.response.send_message.call_args.args[0]
    zones.invalidate("2491")
    i = _i()
    with patch("cogs.zones.api_client") as fake:
        fake.get = AsyncMock(return_value=list(ZONES))
        await v.edit_btn.callback(i)
    m = i.response.send_modal.call_args.args[0]
    assert isinstance(m, EditTPModal)
    assert [o.default for o in m.zone.options] == [True, False]


@pytest.mark.asyncio
async def test_edit_button_total_latency_cold_cache():
    """Edit buttons defer first, so slow zone + record fetches can't hit Discord's 3s limit."""
    from cogs.ratholes import EditRatholeButton

    async def slow_zones(*a, **k):
        await asyncio.sleep(0.2)
        return list(ZONES)

    async def slow_records(*a, **k):
        await asyncio.sleep(0.2)
        return [{"id": 1, "rathole_name": "Cave"}]

    i = _i()
    with patch("cogs.zones.api_client") as fz, patch("cogs.ratholes._fetch_ratholes", new=slow_records):
        fz.get = slow_zones
        t = time.monotonic()
        await EditRatholeButton("2491").callback(i)
        elapsed = time.monotonic() - t
    assert elapsed >= 0.4
    i.response.defer.assert_awaited_once()
    assert i.followup.send.await_count == 1
