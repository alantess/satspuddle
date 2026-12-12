"""An LRU cache for async functions.

``functools.lru_cache`` caches the coroutine object an ``async def`` returns, which
can only be awaited once; this caches the awaited result instead.
"""

import functools
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Hashable


def async_lru_cache[**P, R](
    maxsize: int = 128,
) -> Callable[[Callable[P, Awaitable[R]]], Callable[P, Awaitable[R]]]:
    """Cache up to ``maxsize`` results of an async function, evicting the least recently used.

    Arguments must be hashable. Exceptions are not cached. Concurrent calls with the same
    arguments that both miss each run the function; the last result to finish is kept.
    """
    if maxsize < 1:
        raise ValueError("maxsize must be at least 1")

    def decorator(fn: Callable[P, Awaitable[R]]) -> Callable[P, Awaitable[R]]:
        cache: OrderedDict[Hashable, R] = OrderedDict()

        @functools.wraps(fn)
        async def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            key = (args, tuple(sorted(kwargs.items())))
            if key in cache:
                cache.move_to_end(key)
                return cache[key]
            result = await fn(*args, **kwargs)
            cache[key] = result
            if len(cache) > maxsize:
                cache.popitem(last=False)
            return result

        wrapper.cache_clear = cache.clear  # type: ignore[attr-defined]
        return wrapper

    return decorator


__all__ = ["async_lru_cache"]
