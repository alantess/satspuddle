"""Fetch transactions from a Bitcoin Core node, with an in-process LRU cache.

Results are cached per (txid, node config): a transaction never changes, so a cached
result never goes stale.

Typical usage example:

    tx = await get_parsed_transaction(txid)
    fee = tx.fee(await input_values(tx))
"""

from typing import Any

import anyio

from satspuddle.tx.parser import parse_transaction
from satspuddle.tx.transaction import Transaction, TxOut
from satspuddle.utils.cache import async_lru_cache
from satspuddle.utils.encoding import hash_to_hex
from satspuddle.utils.log import get_logger, log_error
from satspuddle.utils.rpc import AsyncBitcoinRPC, RPCConfig

log = get_logger("tx_fetch")

CACHE_SIZE = 1024


def _cache_key(txid: str, cfg: RPCConfig | None = None, rpc: AsyncBitcoinRPC | None = None):
    # Per (txid, node config), whichever connection did the fetching.
    return txid, rpc.cfg if rpc else cfg or RPCConfig.from_env()


@async_lru_cache(maxsize=CACHE_SIZE, key=_cache_key)
async def get_raw_transaction(
    txid: str, cfg: RPCConfig | None = None, rpc: AsyncBitcoinRPC | None = None
) -> str:
    """Return the raw transaction hex for txid.

    Args:
        txid: The transaction id, hex in display order.
        cfg: The node to ask; defaults to RPCConfig.from_env(). Unused if rpc is given.
        rpc: An open client to reuse: opening one costs about as much as the lookup.
    """
    if rpc:
        return await rpc.call("getrawtransaction", txid)
    async with AsyncBitcoinRPC(cfg or RPCConfig.from_env()) as own_rpc:
        return await own_rpc.call("getrawtransaction", txid)


@async_lru_cache(maxsize=CACHE_SIZE, key=_cache_key)
async def get_parsed_transaction(
    txid: str, cfg: RPCConfig | None = None, rpc: AsyncBitcoinRPC | None = None
) -> Transaction:
    return parse_transaction(await get_raw_transaction(txid, cfg, rpc))


@async_lru_cache(maxsize=CACHE_SIZE)
async def get_transaction(txid: str, cfg: RPCConfig | None = None) -> dict[str, Any]:
    """Return txid decoded by the node; the dict is shared with the cache, so copy it."""
    # Decodes the raw hex: the verbose getrawtransaction adds confirmations, which
    # change with every block and would go stale in the cache.
    async with AsyncBitcoinRPC(cfg or RPCConfig.from_env()) as rpc:
        raw = await get_raw_transaction(txid, rpc=rpc)
        return await rpc.call("decoderawtransaction", raw)


async def prev_outputs(tx: Transaction, cfg: RPCConfig | None = None) -> list[TxOut]:
    """Return the output each input of tx spends, fetching earlier transactions concurrently."""
    if tx.is_coinbase:
        raise log_error(log, ValueError("a coinbase transaction spends no outputs"))

    prev_txs: dict[bytes, Transaction] = {}
    txids = {tx_in.previous_output.txid for tx_in in tx.inputs}
    log.debug("tx %s: fetching %d previous transactions", tx.id(), len(txids))

    async with AsyncBitcoinRPC(cfg or RPCConfig.from_env()) as rpc:

        async def fetch(txid: bytes) -> None:
            prev_txs[txid] = await get_parsed_transaction(hash_to_hex(txid), rpc=rpc)

        async with anyio.create_task_group() as tg:
            for txid in txids:
                tg.start_soon(fetch, txid)

    return [
        prev_txs[tx_in.previous_output.txid].outputs[tx_in.previous_output.index]
        for tx_in in tx.inputs
    ]


async def input_values(tx: Transaction, cfg: RPCConfig | None = None) -> list[int]:
    return [prev_output.value for prev_output in await prev_outputs(tx, cfg)]
