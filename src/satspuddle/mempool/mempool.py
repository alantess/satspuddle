"""Typed mempool entries and a per-block summary of the mempool.

The node reports fees in BTC; entries hold satoshis. Most of the mempool pays under
1 sat/vB, so mempool fee rates are floats (fee / vsize), unlike a block's whole sat/vB.
``vsize`` is sigop-adjusted, as ``getmempoolinfo`` sums it, so statistics weight by it.
Stats use the base fee rate (exact, fixed for a transaction's life); the chunk fields
(Core 31's cluster mempool: the fee rate it would be mined at) are kept for later use.

Typical usage example:

    entries = await fetch_mempool(rpc)
    stats = mempool_stats(height + 1, int(time.time()), entries.values())
    stats.feerate_percentiles  # 10th..90th percentile sat/vB, weighted by vsize
    MempoolExit.of(entries[txid], exit_time=int(time.time()), mined=True)
"""

from bisect import bisect_left
from collections.abc import Collection, Mapping
from dataclasses import dataclass, fields
from itertools import accumulate
from operator import attrgetter
from typing import Any, Self

from satspuddle.block.fees import PERCENTILES, weighted_percentiles
from satspuddle.tx.constants import WITNESS_SCALE_FACTOR
from satspuddle.utils.helpers import btc_to_sats
from satspuddle.utils.rpc import AsyncBitcoinRPC

__all__ = [
    "FEERATE_LEVELS",
    "MempoolEntry",
    "MempoolExit",
    "MempoolStats",
    "fetch_mempool",
    "mempool_stats",
]

# In sat/vB, for vsize_above. Stored rows rely on this order: add new levels at the end.
FEERATE_LEVELS = (0.5, 1.0, 2.0, 5.0, 10.0, 20.0, 50.0, 100.0, 0.1, 0.2, 0.3)


@dataclass(frozen=True, slots=True)
class MempoolEntry:
    """One waiting transaction, from ``getmempoolentry`` or ``getrawmempool true``.

    Attributes:
        txid: The transaction id, display order.
        fee: Base fee, in satoshis.
        vsize: Virtual size, sigop-adjusted as the node counts it.
        weight: BIP 141 weight.
        entry_time: When the node first saw it, unix seconds (node clock).
        entry_height: The tip height when it entered.
        chunk_fee: Fee of the chunk it would be mined with, in satoshis.
        chunk_weight: Weight of that chunk.
    """

    txid: str
    fee: int
    vsize: int
    weight: int
    entry_time: int
    entry_height: int
    chunk_fee: int
    chunk_weight: int

    @classmethod
    def from_rpc(cls, txid: str, info: Mapping[str, Any]) -> Self:
        fees = info["fees"]
        return cls(
            txid=txid,
            fee=btc_to_sats(fees["base"]),
            vsize=info["vsize"],
            weight=info["weight"],
            entry_time=info["time"],
            entry_height=info["height"],
            chunk_fee=btc_to_sats(fees["chunk"]),
            chunk_weight=info["chunkweight"],
        )

    @property
    def feerate(self) -> float:
        """Base fee rate, sat/vB."""
        return self.fee / self.vsize

    @property
    def chunk_feerate(self) -> float:
        """The chunk's fee rate, sat/vB: what it would be mined at."""
        return self.chunk_fee * WITNESS_SCALE_FACTOR / self.chunk_weight


_entry_values = attrgetter(*(f.name for f in fields(MempoolEntry)))


@dataclass(frozen=True, slots=True)
class MempoolExit(MempoolEntry):
    """A mempool entry plus how it left: mined, or removed (RBF, eviction, expiry, conflict).

    Attributes:
        exit_time: When the removal was seen, unix seconds (our clock): when recv() decoded
            the event, which can lag ZMQ's arrival while the tracker is busy.
        mined: True if a block confirmed it.
    """

    exit_time: int
    mined: bool

    @classmethod
    def of(cls, entry: MempoolEntry, exit_time: int, mined: bool) -> Self:
        return cls(*_entry_values(entry), exit_time=exit_time, mined=mined)


@dataclass(frozen=True, slots=True)
class MempoolStats:
    """A summary of the mempool just before a block.

    Attributes:
        height: The height of the block it preceded.
        time: When it was taken, unix seconds: when recv() decoded the block's event, which
            can lag ZMQ's arrival while the tracker is busy.
        count: Transactions waiting.
        total_vsize: Their summed vsize (getmempoolinfo's ``bytes``).
        total_fee: Their summed base fees, in satoshis.
        feerate_percentiles: 10th, 25th, 50th, 75th and 90th percentile fee rates, sat/vB,
            weighted by vsize.
        vsize_above: vbytes paying at least each FEERATE_LEVELS fee rate, in that order.
    """

    height: int
    time: int
    count: int
    total_vsize: int
    total_fee: int
    feerate_percentiles: tuple[float, ...]
    vsize_above: tuple[int, ...]


async def fetch_mempool(rpc: AsyncBitcoinRPC) -> dict[str, MempoolEntry]:
    """Every waiting transaction, by txid (``getrawmempool true``, ~1.4 s on mainnet)."""
    entries = await rpc.call("getrawmempool", True)
    return {txid: MempoolEntry.from_rpc(txid, info) for txid, info in entries.items()}


def mempool_stats(height: int, time: int, entries: Collection[MempoolEntry]) -> MempoolStats:
    """Summarize the mempool just before block height; all zeros when it is empty."""
    pairs = sorted((e.feerate, e.vsize) for e in entries)  # one sort serves every statistic
    rates = [rate for rate, _ in pairs]
    below = [0, *accumulate(vsize for _, vsize in pairs)]  # below[i]: vsize of the i cheapest
    total_vsize = below[-1]
    return MempoolStats(
        height=height,
        time=time,
        count=len(pairs),
        total_vsize=total_vsize,
        total_fee=sum(e.fee for e in entries),
        feerate_percentiles=weighted_percentiles(pairs) or (0.0,) * len(PERCENTILES),
        vsize_above=tuple(total_vsize - below[bisect_left(rates, x)] for x in FEERATE_LEVELS),
    )
