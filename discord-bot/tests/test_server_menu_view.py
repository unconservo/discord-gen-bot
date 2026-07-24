"""Regression: ensure ServerMenuView actually contains a TPCheckMenuButton."""

from __future__ import annotations

from cogs.dashboard import ServerMenuView


def test_server_menu_view_includes_tp_check_button():
    view = ServerMenuView(server="2491")
    labels = [getattr(item, "label", None) for item in view.children]
    assert "TP Check" in labels, f"Expected TP Check button, got {labels!r}"


def test_server_menu_view_no_players_online_button():
    """Regression: PlayersButton was removed after BM API went paid."""
    view = ServerMenuView(server="2491")
    labels = [getattr(item, "label", None) for item in view.children]
    assert "Players Online" not in labels
