"""Fetch transactions from a Bitcoin Core node.

Results are cached per (txid, cfg): a transaction's bytes never change, so a cached
answer never goes stale. Only immutable data is returned, which is why
``get_transaction`` decodes the raw hex instead of asking for the verbose form, whose
``confirmations`` field changes with every block.
"""

from typing import Any

import anyio

from btc.tx.parser import parse_transaction
from btc.tx.transaction import Transaction, TxOut
from btc.utils.cache import async_lru_cache
from btc.utils.rpc import AsyncBitcoinRPC, RPCConfig

CACHE_SIZE = 1024


def _cache_key(txid: str, cfg: RPCConfig | None = None, rpc: AsyncBitcoinRPC | None = None):
    """Cache per (txid, node config), whichever connection did the fetching."""
    return txid, rpc.cfg if rpc else cfg or RPCConfig.from_env()


@async_lru_cache(maxsize=CACHE_SIZE, key=_cache_key)
async def get_raw_transaction(
    txid: str, cfg: RPCConfig | None = None, rpc: AsyncBitcoinRPC | None = None
) -> str:
    """Return the raw transaction hex for ``txid``.

    Pass ``rpc``, an open client, to reuse its connection: opening one costs about as
    much as the lookup itself. Otherwise a client is opened for this call from ``cfg``,
    which defaults to ``RPCConfig.from_env()``. The network (mainnet, testnet, ...) is
    whichever node the config points at.
    """
    if rpc:
        return await rpc.call("getrawtransaction", txid)
    async with AsyncBitcoinRPC(cfg or RPCConfig.from_env()) as own_rpc:
        return await own_rpc.call("getrawtransaction", txid)


@async_lru_cache(maxsize=CACHE_SIZE)
async def get_transaction(txid: str, cfg: RPCConfig | None = None) -> dict[str, Any]:
    """Return ``txid`` decoded by the node: version, inputs, outputs, scripts, amounts.

    The returned dict is shared with the cache: copy it before changing it.
    """
    async with AsyncBitcoinRPC(cfg or RPCConfig.from_env()) as rpc:
        raw = await get_raw_transaction(txid, rpc=rpc)
        return await rpc.call("decoderawtransaction", raw)


async def prev_outputs(tx: Transaction, cfg: RPCConfig | None = None) -> list[TxOut]:
    """Return the output each input of ``tx`` spends: its value and its script.

    The previous transactions are fetched concurrently over one connection (at most
    the client's ``max_concurrency`` calls at a time), each one once even when several
    inputs spend its outputs, and through the cache.
    """
    if tx.is_coinbase:
        raise ValueError("a coinbase transaction spends no outputs")

    prev_txs: dict[bytes, Transaction] = {}

    async with AsyncBitcoinRPC(cfg or RPCConfig.from_env()) as rpc:

        async def fetch(txid: bytes) -> None:
            raw = await get_raw_transaction(txid[::-1].hex(), rpc=rpc)  # display order
            prev_txs[txid] = parse_transaction(raw)

        async with anyio.create_task_group() as tg:
            for txid in {tx_in.previous_output.txid for tx_in in tx.inputs}:
                tg.start_soon(fetch, txid)

    return [
        prev_txs[tx_in.previous_output.txid].outputs[tx_in.previous_output.index]
        for tx_in in tx.inputs
    ]


async def input_values(tx: Transaction, cfg: RPCConfig | None = None) -> list[int]:
    """Return the value, in satoshis, of the output each input of ``tx`` spends."""
    return [prev_output.value for prev_output in await prev_outputs(tx, cfg)]
