"""An LRU cache decorator for async functions.

functools.lru_cache would cache the coroutine object, which can only be awaited once;
this caches the awaited result instead.

Typical usage example:

    @async_lru_cache(maxsize=1024, key=lambda txid, rpc=None: txid)
    async def fetch(txid, rpc=None): ...

    fetch.cache_clear()
"""

import functools
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Hashable


def async_lru_cache[**P, R](
    maxsize: int = 128,
    key: Callable[..., Hashable] | None = None,
) -> Callable[[Callable[P, Awaitable[R]]], Callable[P, Awaitable[R]]]:
    """Cache an async function's results, evicting the least recently used.

    Args:
        maxsize: The most results kept.
        key: Builds the cache key from the call's arguments; by default all of them,
            which must then be hashable.
    """
    if maxsize < 1:
        raise ValueError("maxsize must be at least 1")

    def decorator(fn: Callable[P, Awaitable[R]]) -> Callable[P, Awaitable[R]]:
        cache: OrderedDict[Hashable, R] = OrderedDict()

        @functools.wraps(fn)
        async def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            k = key(*args, **kwargs) if key else (args, tuple(sorted(kwargs.items())))
            if k in cache:
                cache.move_to_end(k)
                return cache[k]
            # Exceptions aren't cached; concurrent misses on one key each run fn.
            result = await fn(*args, **kwargs)
            cache[k] = result
            if len(cache) > maxsize:
                cache.popitem(last=False)
            return result

        wrapper.cache_clear = cache.clear  # type: ignore[attr-defined]
        return wrapper

    return decorator


__all__ = ["async_lru_cache"]
