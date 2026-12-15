"""An LRU cache for async functions.

``functools.lru_cache`` caches the coroutine object an ``async def`` returns, which
can only be awaited once; this caches the awaited result instead.
"""

import functools
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Hashable


def async_lru_cache[**P, R](
    maxsize: int = 128,
    key: Callable[..., Hashable] | None = None,
) -> Callable[[Callable[P, Awaitable[R]]], Callable[P, Awaitable[R]]]:
    """Cache up to ``maxsize`` results of an async function, evicting the least recently used.

    The cache key is built from all the arguments, which must then be hashable; or, if
    given, by ``key``, called with the same arguments as the function. Exceptions are not
    cached. Concurrent calls with the same key that both miss each run the function; the
    last result to finish is kept.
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
            result = await fn(*args, **kwargs)
            cache[k] = result
            if len(cache) > maxsize:
                cache.popitem(last=False)
            return result

        wrapper.cache_clear = cache.clear  # type: ignore[attr-defined]
        return wrapper

    return decorator


__all__ = ["async_lru_cache"]
