"""Tests for config: fail-fast validation and no duplicate definitions."""

import importlib
import re
from pathlib import Path

import pytest

import config


def test_validate_ok_when_env_set(monkeypatch):
    monkeypatch.setattr(config, "TOKEN", "abc")
    monkeypatch.setattr(config, "API_KEY", "xyz")
    config.validate()  # should not raise


def test_validate_raises_when_missing(monkeypatch):
    monkeypatch.setattr(config, "TOKEN", None)
    monkeypatch.setattr(config, "API_KEY", None)
    with pytest.raises(RuntimeError, match="TOKEN"):
        config.validate()


def test_no_duplicate_spam_map_definition():
    src = Path(config.__file__).read_text()
    matches = re.findall(r"^API_SPAM_MAP: str = ", src, flags=re.MULTILINE)
    assert len(matches) == 1, "API_SPAM_MAP must be defined exactly once"


def test_default_role_defined_and_int():
    assert hasattr(config, "DEFAULT_ROLE")
    assert isinstance(config.DEFAULT_ROLE, int)
