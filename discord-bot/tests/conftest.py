"""Pytest configuration for the discord-bot test suite."""

import os
import sys
from pathlib import Path

# Make top-level modules importable (config, api_client, state, utils, cogs.*).
ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

# Ensure the config validator has satisfying values during tests.
os.environ.setdefault("TOKEN", "fake-test-token")
os.environ.setdefault("API_KEY", "fake-test-api-key")
