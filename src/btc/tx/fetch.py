"""Fetch transactions from a Bitcoin Core node.

Results are cached per (txid, cfg): a transaction's bytes never change, so a cached
answer never goes stale. Only immutable data is returned, which is why
``get_transaction`` decodes the raw hex instead of asking for the verbose form, whose
``confirmations`` field changes with every block.
"""

from typing import Any

from btc.utils.cache import async_lru_cache
from btc.utils.rpc import AsyncBitcoinRPC, RPCConfig

CACHE_SIZE = 1024


@async_lru_cache(maxsize=CACHE_SIZE)
async def get_raw_transaction(txid: str, cfg: RPCConfig | None = None) -> str:
    """Return the raw transaction hex for ``txid``.

    The network (mainnet, testnet, ...) is whichever node ``cfg`` points at;
    it defaults to ``RPCConfig.from_env()``.
    """
    async with AsyncBitcoinRPC(cfg or RPCConfig.from_env()) as rpc:
        return await rpc.call("getrawtransaction", txid)


@async_lru_cache(maxsize=CACHE_SIZE)
async def get_transaction(txid: str, cfg: RPCConfig | None = None) -> dict[str, Any]:
    """Return ``txid`` decoded by the node: version, inputs, outputs, scripts, amounts.

    The returned dict is shared with the cache: copy it before changing it.
    """
    raw = await get_raw_transaction(txid, cfg)
    async with AsyncBitcoinRPC(cfg or RPCConfig.from_env()) as rpc:
        return await rpc.call("decoderawtransaction", raw)
