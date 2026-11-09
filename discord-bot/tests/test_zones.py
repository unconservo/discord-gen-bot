"""Tests for the Zones feature and zone dropdowns across other cogs."""

from __future__ import annotations

import asyncio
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


def _interaction():
    return SimpleNamespace(
        response=SimpleNamespace(
            defer=AsyncMock(), send_message=AsyncMock(), send_modal=AsyncMock()
        ),
        followup=SimpleNamespace(send=AsyncMock()),
        user=SimpleNamespace(id=1, name="tester"),
        channel_id=42,
        client=SimpleNamespace(),
    )


def _payload(modal):
    return modal.to_dict()


# ---------------------------------------------------------------- helpers
@pytest.mark.asyncio
async def test_fetch_zones_sorts_and_caches():
    with patch("cogs.zones.api_client") as fake:
        fake.get = AsyncMock(return_value=list(ZONES))
        rows = await zones.fetch_zones("2491")
        await zones.fetch_zones("2491")
        assert [r["zone_name"] for r in rows] == ["North", "South"]
        assert fake.get.await_count == 1
        zones.invalidate("2491")
        await zones.fetch_zones("2491")
        assert fake.get.await_count == 2


@pytest.mark.asyncio
async def test_require_zone_names_blocks_when_empty():
    i = _interaction()
    with patch("cogs.zones.api_client") as fake:
        fake.get = AsyncMock(return_value=[])
        assert await zones.require_zone_names(i, "2491") is None
    msg = i.response.send_message.call_args.args[0]
    assert "add one first" in msg


@pytest.mark.asyncio
async def test_require_zone_names_handles_slow_backend():
    async def slow(*_a, **_k):
        await asyncio.sleep(0.3)
        return list(ZONES)

    i = _interaction()
    with patch("cogs.zones.api_client") as fake, patch.object(zones, "FAST_TIMEOUT_SECONDS", 0.05):
        fake.get = slow
        assert await zones.require_zone_names(i, "2491") is None
        assert "loading" in i.response.send_message.call_args.args[0]
        await asyncio.sleep(0.4)  # background fetch completes and fills cache
        names = await zones.require_zone_names(_interaction(), "2491")
    assert names == ["North", "South"]


def test_zone_select_marks_current_default():
    s = zones.zone_select(["North", "South"], "South")
    assert [o.default for o in s.options] == [False, True]


def test_zone_select_caps_at_25():
    s = zones.zone_select([f"z{i}" for i in range(40)])
    assert len(s.options) == 25


# ---------------------------------------------------------------- zone CRUD
@pytest.mark.asyncio
async def test_zone_add_modal_calls_api_and_invalidates():
    zones._cache["2491"] = (0, [])
    m = zones.ZoneAddModal("2491")
    m.zone_name._value = "  East  "
    with patch("cogs.zones.api_client") as fake:
        fake.get = AsyncMock(return_value={"ok": True})
        await m.on_submit(_interaction())
        assert fake.get.call_args.args[1] == {"server": "2491", "zone_name": "East"}
    assert "2491" not in zones._cache


@pytest.mark.asyncio
async def test_zone_rename_modal_prefills_and_sends_id():
    m = zones.ZoneRenameModal("2491", ZONES[0])
    assert m.zone_name.default == "South"
    m.zone_name._value = "Deep South"
    with patch("cogs.zones.api_client") as fake:
        fake.get = AsyncMock(return_value={"ok": True})
        await m.on_submit(_interaction())
        assert fake.get.call_args.args[1] == {"id": 2, "server": "2491", "zone_name": "Deep South"}


@pytest.mark.asyncio
async def test_zone_delete_select_calls_api():
    s = zones.ZoneDeleteSelect("2491", ZONES)
    s._values = ["1"]
    with patch("cogs.zones.api_client") as fake:
        fake.get = AsyncMock(return_value={"ok": True})
        await s.callback(_interaction())
        assert fake.get.call_args.args[1] == {"id": 1, "server": "2491"}


def test_zones_embed_lists_names_and_empty_state():
    assert "No zones" in zones.zones_embed("2491", []).description
    e = zones.zones_embed("2491", ZONES)
    assert "North" in e.description and "South" in e.description


@pytest.mark.asyncio
async def test_server_menu_has_zones_button():
    from cogs.dashboard import ServerMenuView

    with patch("cogs.zones.warm"):
        v = ServerMenuView("2491")
    ids = [getattr(c, "custom_id", "") for c in v.children]
    assert "oao:menu:zones:2491" in ids


# ---------------------------------------------------------------- dropdowns in other forms
@pytest.mark.asyncio
async def test_generator_add_modal_uses_zone_dropdown():
    from cogs.generators import AddModal

    m = AddModal("2491", ["North", "South"])
    assert "Server" not in [getattr(c, "label", None) for c in m.children]
    _payload(m)
    m.name._value = "Gen1"
    m.days._value = "3"
    m.subzone._values = ["North"]
    with patch("cogs.generators.api_client") as fake, patch(
        "cogs.generators.refresh_dashboard", new=AsyncMock()
    ):
        fake.get = AsyncMock(return_value={"ok": True})
        await m.on_submit(_interaction())
        p = fake.get.call_args.args[1]
    assert p["server"] == "2491" and p["subzone"] == "North" and p["name"] == "Gen1"


@pytest.mark.asyncio
async def test_generator_add_button_without_server_asks_for_server():
    from cogs.generators import AddButton, AddServerSelectView

    i = _interaction()
    await AddButton(None).callback(i)
    assert isinstance(i.response.send_message.call_args.kwargs["view"], AddServerSelectView)


@pytest.mark.asyncio
async def test_generator_add_button_blocks_without_zones():
    from cogs.generators import AddButton

    i = _interaction()
    with patch("cogs.zones.api_client") as fake:
        fake.get = AsyncMock(return_value=[])
        await AddButton("2491").callback(i)
    i.response.send_modal.assert_not_awaited()
    assert "add one first" in i.response.send_message.call_args.args[0]


@pytest.mark.asyncio
async def test_generator_subzone_modal_sends_selected_zone():
    from cogs.generators import SubzoneModal

    m = SubzoneModal("Gen1", ["North", "South"], "South")
    m.subzone._values = ["North"]
    with patch("cogs.generators.api_client") as fake, patch(
        "cogs.generators.refresh_dashboard", new=AsyncMock()
    ):
        fake.get = AsyncMock(return_value={"ok": True})
        await m.on_submit(_interaction())
        assert fake.get.call_args.args[1] == {"name": "Gen1", "subzone": "North"}


@pytest.mark.asyncio
async def test_dino_add_and_edit_send_zone():
    from cogs.dinos import AddDinoFeedModal, EditDinoFeedModal

    a = AddDinoFeedModal("2491", ["North"])
    _payload(a)
    a.tp_name._value = "Feed1"
    a.zone._values = ["North"]
    e = EditDinoFeedModal(7, {"tp_name": "Feed1", "zone": "North"}, ["North", "South"])
    e.zone._values = ["South"]
    e.tp_name._value = "Feed1"
    with patch("cogs.dinos.api_client") as fake:
        fake.get = AsyncMock(return_value={"ok": True})
        await a.on_submit(_interaction())
        assert fake.get.call_args.args[1]["zone"] == "North"
        await e.on_submit(_interaction())
        assert fake.get.call_args.args[1] == {"id": 7, "tp_name": "Feed1", "zone": "South"}


@pytest.mark.asyncio
async def test_spam_zone_name_comes_from_dropdown():
    from cogs.spam_zones import AddZoneModal, EditZoneModal

    a = AddZoneModal("2491", ["North"])
    _payload(a)
    a.zone._values = ["North"]
    a.description._value = "lots of spam"
    e = EditZoneModal(3, "North", "d", ["North", "South"])
    assert [o.default for o in e.zone.options] == [True, False]
    e.zone._values = ["South"]
    e.description._value = "d2"
    with patch("cogs.spam_zones.api_client") as fake:
        fake.get = AsyncMock(return_value={"ok": True})
        await a.on_submit(_interaction())
        assert fake.get.call_args.args[1]["zone_name"] == "North"
        await e.on_submit(_interaction())
        assert fake.get.call_args.args[1]["zone_name"] == "South"


def test_rathole_and_tp_embeds_show_zone():
    from cogs.ratholes import _rathole_embed
    from cogs.tp_check import _match, _tp_embed

    r = _rathole_embed({"rathole_name": "Cave", "zone": "North"}, 0, 1, "2491")
    assert any(f.name == "Zone" and f.value == "North" for f in r.fields)
    t = _tp_embed({"tp_name": "TP", "zone": "South"}, 0, 1, "2491")
    assert any(f.name == "Zone" and f.value == "South" for f in t.fields)
    assert _match({"tp_name": "TP", "zone": "South"}, "south")


def test_all_zone_modals_serialize_for_discord():
    from cogs.ratholes import AddRatholeModal, EditRatholeModal
    from cogs.tp_check import AddTPModal, EditTPModal

    for m in (
        AddRatholeModal("2491", ["North"]),
        EditRatholeModal("2491", {"rathole_name": "Cave"}, ["North"]),
        AddTPModal("2491", ["North"]),
        EditTPModal("2491", {"tp_name": "TP"}, ["North"]),
    ):
        d = _payload(m)
        assert len(d["components"]) <= 5
        assert any(c["type"] == 18 for c in d["components"])  # Label component


@pytest.mark.asyncio
async def test_zone_add_rejects_blank_and_reports_backend_error():
    m = zones.ZoneAddModal("2491")
    m.zone_name._value = "   "
    i = _interaction()
    with patch("cogs.zones.api_client") as fake:
        fake.get = AsyncMock(return_value={"ok": True})
        await m.on_submit(i)
        fake.get.assert_not_awaited()
    assert "empty" in i.followup.send.call_args.args[0]

    m.zone_name._value = "East"
    i = _interaction()
    with patch("cogs.zones.api_client") as fake:
        fake.get = AsyncMock(return_value={"error": "db down"})
        await m.on_submit(i)
    assert "db down" in i.followup.send.call_args.args[0]


@pytest.mark.asyncio
async def test_invalidate_during_inflight_fetch_does_not_cache_stale():
    async def slow(*_a, **_k):
        await asyncio.sleep(0.05)
        return list(ZONES)

    with patch("cogs.zones.api_client") as fake:
        fake.get = slow
        t = asyncio.ensure_future(zones.fetch_zones("2491"))
        await asyncio.sleep(0)
        zones.invalidate("2491")
        await t
    assert "2491" not in zones._cache


def test_action_view_carries_current_subzone():
    from cogs.generators import _action_view

    v = _action_view([{"name": "G", "server": "2491", "subzone": "North"}], "G")
    assert v.server == "2491" and v.current_subzone == "North"
