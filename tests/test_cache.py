"""Tests for async_lru_cache: hits, LRU eviction, exceptions, clearing and keys.

Typical usage example:

    uv run pytest tests/test_cache.py
"""

import anyio
import pytest

from btc.utils.cache import async_lru_cache


def make_counted(maxsize: int):
    calls: list[int] = []

    @async_lru_cache(maxsize=maxsize)
    async def square(x: int) -> int:
        calls.append(x)
        return x * x

    return square, calls


def test_repeat_call_hits_cache():
    square, calls = make_counted(maxsize=2)

    async def main():
        assert await square(3) == 9
        assert await square(3) == 9

    anyio.run(main)
    assert calls == [3]


def test_evicts_least_recently_used():
    square, calls = make_counted(maxsize=2)

    async def main():
        await square(1)
        await square(2)
        await square(1)  # 1 is now most recent
        await square(3)  # evicts 2
        await square(1)  # still cached
        await square(2)  # refetched

    anyio.run(main)
    assert calls == [1, 2, 3, 2]


def test_exceptions_are_not_cached():
    attempts = 0

    @async_lru_cache(maxsize=4)
    async def flaky() -> str:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise ConnectionError
        return "ok"

    with pytest.raises(ConnectionError):
        anyio.run(flaky)
    assert anyio.run(flaky) == "ok"
    assert anyio.run(flaky) == "ok"
    assert attempts == 2


def test_cache_clear():
    square, calls = make_counted(maxsize=2)
    anyio.run(square, 4)
    square.cache_clear()
    anyio.run(square, 4)
    assert calls == [4, 4]


def test_rejects_zero_maxsize():
    with pytest.raises(ValueError):
        async_lru_cache(maxsize=0)


def test_key_function_decides_what_is_cached_together():
    calls: list[tuple[int, str]] = []

    @async_lru_cache(maxsize=4, key=lambda x, via="": x)  # `via` is not part of the key
    async def fetch(x: int, via: str = "") -> int:
        calls.append((x, via))
        return x * 10

    async def main():
        assert await fetch(1, via="a") == 10
        assert await fetch(1, via="b") == 10  # same key: cached
        assert await fetch(2, via="a") == 20

    anyio.run(main)
    assert calls == [(1, "a"), (2, "a")]
