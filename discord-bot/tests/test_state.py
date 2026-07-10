"""Tests for StateManager persistence + basic locking semantics."""

import asyncio
import json

import pytest

from state import StateManager


@pytest.mark.asyncio
async def test_last_deleted_pop_is_atomic():
    mgr = StateManager()
    await mgr.set_last_deleted("gen-x")
    assert mgr.last_deleted == "gen-x"
    popped = await mgr.pop_last_deleted()
    assert popped == "gen-x"
    assert mgr.last_deleted is None
    # Second pop yields None (no-op).
    assert await mgr.pop_last_deleted() is None


@pytest.mark.asyncio
async def test_refuel_user_default_is_unknown():
    mgr = StateManager()
    assert await mgr.get_refuel_user("missing") == "Unknown"
    await mgr.set_refuel_user("gen-y", "alice")
    assert await mgr.get_refuel_user("gen-y") == "alice"


def test_load_persisted_missing_file_returns_empty(tmp_path, monkeypatch):
    path = tmp_path / "missing.json"
    monkeypatch.setattr("state.STATE_FILE_PATH", path)
    assert StateManager.load_persisted() == []


def test_load_persisted_bad_json_returns_empty(tmp_path, monkeypatch):
    path = tmp_path / "bad.json"
    path.write_text("{ this is not json")
    monkeypatch.setattr("state.STATE_FILE_PATH", path)
    assert StateManager.load_persisted() == []


def test_load_persisted_valid_file(tmp_path, monkeypatch):
    path = tmp_path / "state.json"
    path.write_text(
        json.dumps(
            {
                "dashboards": [
                    {"channel_id": 111, "message_id": 222},
                    {"channel_id": 333, "message_id": 444},
                ]
            }
        )
    )
    monkeypatch.setattr("state.STATE_FILE_PATH", path)
    result = StateManager.load_persisted()
    assert result == [(111, 222), (333, 444)]
