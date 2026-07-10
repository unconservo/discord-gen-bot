"""Tests for the ApiClient retry + backoff behaviour."""

import asyncio
from unittest.mock import patch

import pytest

from api_client import ApiClient


class _FakeResponseCtx:
    def __init__(self, body: str) -> None:
        self._body = body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False

    async def text(self) -> str:
        return self._body


class _TimeoutCtx:
    async def __aenter__(self):
        raise asyncio.TimeoutError()

    async def __aexit__(self, *_):
        return False


class _FakeSession:
    """Programmable aiohttp.ClientSession stand-in."""

    def __init__(self, *_a, **_kw):
        pass

    def request(self, method, url, params=None, data=None):  # noqa: ARG002
        return _FakeSession.next_response()  # type: ignore[attr-defined]

    @property
    def closed(self) -> bool:
        return False

    async def close(self) -> None:  # pragma: no cover
        pass

    # Test-controlled queue --------------------------------------------------
    _queue: list = []

    @classmethod
    def next_response(cls):
        cls._call_count += 1
        return cls._queue.pop(0)

    _call_count: int = 0

    @classmethod
    def reset(cls, queue):
        cls._queue = list(queue)
        cls._call_count = 0


@pytest.mark.asyncio
async def test_retries_then_success():
    _FakeSession.reset(
        [
            _TimeoutCtx(),
            _TimeoutCtx(),
            _FakeResponseCtx('[{"name": "g1"}]'),
        ]
    )
    client = ApiClient(retry_attempts=3, retry_base_delay=0.0)
    with patch("api_client.aiohttp.ClientSession", _FakeSession):
        result = await client.get("https://example.com/x")
    assert result == [{"name": "g1"}]
    assert _FakeSession._call_count == 3
    await client.close()


@pytest.mark.asyncio
async def test_total_failure_returns_empty_list():
    _FakeSession.reset([_TimeoutCtx(), _TimeoutCtx(), _TimeoutCtx()])
    client = ApiClient(retry_attempts=3, retry_base_delay=0.0)
    with patch("api_client.aiohttp.ClientSession", _FakeSession):
        result = await client.get("https://example.com/x")
    assert result == []
    assert _FakeSession._call_count == 3
    await client.close()


@pytest.mark.asyncio
async def test_empty_body_returns_empty_list():
    _FakeSession.reset([_FakeResponseCtx("")])
    client = ApiClient(retry_attempts=1, retry_base_delay=0.0)
    with patch("api_client.aiohttp.ClientSession", _FakeSession):
        result = await client.get("https://example.com/x")
    assert result == []
    await client.close()
