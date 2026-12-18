"""Tests for mempool entries, stats and the ZMQ sequence tracker: hand-built entries and a
fake node first, then the live node (BTC_RPC_* and BTC_ZMQ_* env vars): stats against
getmempoolinfo and the tracker in exact sync with getrawmempool. The live tests never
skip, so without a reachable node they fail.

Typical usage example:

    uv run pytest tests/test_mempool.py
"""

import time
from dataclasses import fields
from pathlib import Path
from typing import Any, cast

import anyio
import pytest
from node import node_run

from btc.block.block import Block
from btc.mempool.mempool import (
    FEERATE_LEVELS,
    MempoolEntry,
    MempoolExit,
    fetch_mempool,
    mempool_stats,
)
from btc.mempool.tracker import BlockUpdate, MempoolTracker
from btc.utils.helpers import btc_to_sats
from btc.utils.rpc import AsyncBitcoinRPC, RPCError
from btc.utils.zmq_client import SequenceEvent, SequenceLabel, Topic, ZMQConfig, ZMQSubscriber

RAW_170 = bytes.fromhex((Path(__file__).parent / "data/block_170.hex").read_text())
HASH_169 = "000000002a22cfee1f2c846adbd12b3e183d4f97683f85dad08a79780a84bd55"
HASH_170 = Block.deserialize(RAW_170).id()
TX_170 = "f4184fc596403b9d638783cf57adfe4c75c605f6356fbc91338530e9831e9e16"  # spends to Hal
OTHER = "00" * 32  # a block hash that is nobody's parent

SAMPLE = {  # getmempoolentry, trimmed
    "vsize": 126, "weight": 501, "time": 1797008972, "height": 980363, "chunkweight": 8526,
    "fees": {"base": 1.3e-07, "modified": 1.3e-07, "chunk": 2.21e-06},
}  # fmt: skip


def info(fee: int, vsize: int = 100) -> dict[str, Any]:
    """A getmempoolentry result paying fee sats, alone in its chunk."""
    btc = fee / 1e8
    return {
        "vsize": vsize, "weight": vsize * 4, "time": 1, "height": 169,
        "chunkweight": vsize * 4, "fees": {"base": btc, "chunk": btc},
    }  # fmt: skip


def entry(txid: str, fee: int, vsize: int = 100) -> MempoolEntry:
    return MempoolEntry.from_rpc(txid, info(fee, vsize))


class FakeRPC:
    """The node's answers for the tracker: a mempool, a tip, block 170 over REST.

    Attributes:
        pool: The node's mempool, txid -> getmempoolentry result.
        verbose: What ``getrawmempool true`` returns; None: the pool.
        txids: The txids ``getrawmempool false true`` returns; None: the pool's.
        calls: Every method called, in order.
    """

    def __init__(self, pool: dict[str, dict[str, Any]], tip: str = HASH_169, height: int = 169):
        self.pool, self.tip, self.height, self.seq = pool, tip, height, 100
        self.verbose: dict[str, dict[str, Any]] | None = None
        self.txids: list[str] | None = None
        self.calls: list[str] = []

    async def call(self, method: str, *params: Any) -> Any:
        self.calls.append(method)
        match method, params:
            case "getblockchaininfo", ():
                return {"bestblockhash": self.tip, "blocks": self.height}
            case "getrawmempool", (True,):
                return dict(self.pool if self.verbose is None else self.verbose)
            case "getrawmempool", (False, True):
                txids = list(self.pool) if self.txids is None else self.txids
                return {"txids": txids, "mempool_sequence": self.seq}
            case "getmempoolentry", (txid,):
                if txid not in self.pool:
                    raise RPCError(-5, "Transaction not in mempool")
                return self.pool[txid]
            case "getblockheader", (block_hash,) if block_hash == HASH_170:
                return {"height": 170, "previousblockhash": HASH_169}
        raise AssertionError(f"unexpected call {method}{params}")

    async def rest(self, path: str) -> bytes:
        assert path == f"block/{HASH_170}.bin"
        return RAW_170


def seeded(pool: dict[str, dict[str, Any]]) -> tuple[MempoolTracker, FakeRPC]:
    rpc = FakeRPC(pool)
    tracker = MempoolTracker(cast(AsyncBitcoinRPC, rpc))
    anyio.run(tracker.seed)
    return tracker, rpc


def apply(tracker: MempoolTracker, label: str, txid: str, seq: int | None = None, time: int = 7):
    return anyio.run(tracker.apply, SequenceEvent(txid, SequenceLabel(label), seq), time)


def connect(tracker: MempoolTracker, time: int = 7) -> BlockUpdate:
    """Apply block 170's C event."""
    update = apply(tracker, "C", HASH_170, time=time)
    assert update is not None
    return update


def test_entry_from_rpc():
    e = MempoolEntry.from_rpc("ab", SAMPLE)
    assert (e.fee, e.vsize, e.weight, e.entry_time, e.entry_height, e.chunk_fee) == (
        13, 126, 501, 1797008972, 980363, 221,
    )  # fmt: skip
    assert e.feerate == pytest.approx(0.1032, abs=1e-4)
    assert e.chunk_feerate == pytest.approx(221 * 4 / 8526)


def test_exit_copies_every_entry_field():
    e = MempoolEntry.from_rpc("ab", SAMPLE)
    exit_ = MempoolExit.of(e, exit_time=5, mined=True)
    assert all(getattr(exit_, f.name) == getattr(e, f.name) for f in fields(MempoolEntry))
    assert (exit_.exit_time, exit_.mined) == (5, True)


def test_mempool_stats():
    # 0.5, 2 and 10 sat/vB covering 10%, 30% and 60% of the vsize.
    entries = [entry("a", 50, 100), entry("b", 600, 300), entry("c", 6000, 600)]
    stats = mempool_stats(9, 3, entries)
    assert (stats.height, stats.time, stats.count, stats.total_vsize, stats.total_fee) == (
        9, 3, 3, 1000, 6650,
    )  # fmt: skip
    assert stats.feerate_percentiles == (0.5, 2.0, 10.0, 10.0, 10.0)
    assert FEERATE_LEVELS[:6] == (0.5, 1.0, 2.0, 5.0, 10.0, 20.0)
    assert stats.vsize_above == (1000, 900, 900, 600, 600, 0, 0, 0)

    empty = mempool_stats(9, 3, [])
    assert (empty.count, empty.total_vsize, empty.total_fee) == (0, 0, 0)
    assert (empty.feerate_percentiles, empty.vsize_above) == ((0.0,) * 5, (0,) * 8)


def test_seed():
    rpc_pool = {"b": info(2), "c": info(3)}  # "d" left before its getmempoolentry
    tracker = MempoolTracker(cast(AsyncBitcoinRPC, rpc := FakeRPC(rpc_pool)))
    rpc.verbose = {"a": info(1), "b": info(2)}  # E; then "a" left, "c" and "d" arrived
    rpc.txids = ["b", "c", "d"]  # T
    anyio.run(tracker.seed)
    assert tracker.entries == {"b": entry("b", 2), "c": entry("c", 3)}
    assert (tracker.next_seq, tracker.tip, tracker.height) == (100, HASH_169, 169)


def test_seed_retries_when_a_block_arrives():
    class RacedRPC(FakeRPC):  # block 170 arrives during the first attempt
        tips = iter([HASH_169, HASH_170, HASH_170, HASH_170])

        async def call(self, method: str, *params: Any) -> Any:
            if method == "getblockchaininfo":
                self.tip = next(self.tips)
            return await super().call(method, *params)

    tracker = MempoolTracker(cast(AsyncBitcoinRPC, rpc := RacedRPC({})))
    anyio.run(tracker.seed)
    assert rpc.calls.count("getblockchaininfo") == 4
    assert tracker.tip == HASH_170


@pytest.mark.parametrize(
    ("txid", "seq", "tracked", "next_seq"),
    [("a", 99, False, 100), ("a", 100, True, 101), ("gone", 105, False, 106)],
    ids=["in-seed", "added", "already-left"],
)
def test_tx_added(txid, seq, tracked, next_seq):
    tracker, rpc = seeded({})
    rpc.pool["a"] = info(1)
    assert apply(tracker, "A", txid, seq) is None
    assert (txid in tracker.entries, tracker.next_seq) == (tracked, next_seq)


def test_tx_removed():
    tracker, _ = seeded({"a": info(1)})
    apply(tracker, "R", "unknown", 100)
    apply(tracker, "R", "a", 101, time=9)
    assert (tracker.entries, tracker.next_seq) == ({}, 102)
    assert tracker.take_exits() == (MempoolExit.of(entry("a", 1), 9, mined=False),)
    assert tracker.take_exits() == ()


def test_block_connected_on_tip():
    tracker, rpc = seeded({TX_170: info(10), "kept": info(1), "replaced": info(2)})
    apply(tracker, "R", "replaced", 100, time=5)
    rpc.pool = {"kept": info(4), "new": info(3)}  # the node after the block: CPFP, a new tx

    update = connect(tracker, time=7)
    assert (update.height, update.block.id()) == (170, HASH_170)
    assert (stats := update.stats) is not None
    assert (stats.height, stats.count, stats.total_fee) == (170, 2, 11)
    assert update.exits == (
        MempoolExit.of(entry("replaced", 2), 5, mined=False),
        MempoolExit.of(entry(TX_170, 10), 7, mined=True),
    )
    assert (tracker.tip, tracker.height) == (HASH_170, 170)
    assert tracker.entries == {"kept": entry("kept", 4)}  # refreshed, nothing added


@pytest.mark.parametrize(
    ("tip", "height", "reseeded"),
    [(HASH_170, 170, False), (OTHER, 200, False), (OTHER, 100, True)],
    ids=["already-tip", "below-tip", "above-tip"],
)
def test_block_not_on_tip(tip, height, reseeded):
    tracker, rpc = seeded({})
    tracker.tip, tracker.height = tip, height
    rpc.tip, rpc.height = HASH_170, 170
    calls = len(rpc.calls)
    update = connect(tracker)
    assert (update.height, update.stats) == (170, None)
    assert ("getrawmempool" in rpc.calls[calls:]) == reseeded
    assert tracker.tip == (HASH_170 if reseeded else tip)


@pytest.mark.parametrize(
    ("block_hash", "tip", "height"),
    [(HASH_170, HASH_169, 169), (OTHER, HASH_170, 170)],
    ids=["tip", "not-tip"],
)
def test_block_disconnected(block_hash, tip, height):
    tracker, _ = seeded({})
    tracker.tip, tracker.height = HASH_170, 170
    apply(tracker, "D", block_hash)
    assert (tracker.tip, tracker.height) == (tip, height)


@pytest.mark.parametrize(
    ("last", "seq", "dropped"),
    [(5, 6, 0), (5, 9, 3), (2**32 - 1, 0, 0), (2**32 - 2, 1, 2), (5, 0, 1), (5, 3, 1), (5, 5, 1)],
    ids=["next", "gap", "wrap", "gap-over-wrap", "reset-to-0", "went-back", "repeated"],
)
def test_zmq_counter_gaps(last, seq, dropped):
    """A counter going back (not across a wrap) is a node restart: one drop, so a re-seed."""
    sub = ZMQSubscriber(ZMQConfig({}), [])
    for n in (last, seq):
        sub._decode([b"sequence", b"", n.to_bytes(4, "little")])
    sub.close()
    assert sub.dropped[Topic.SEQUENCE] == dropped


def test_mempool_stats_match_getmempoolinfo():
    async def read(rpc: AsyncBitcoinRPC) -> tuple[Any, ...]:
        with anyio.fail_after(120):
            while True:  # a block between the two calls would empty part of the mempool
                tip = await rpc.call("getbestblockhash")
                entries = await fetch_mempool(rpc)
                core = await rpc.call("getmempoolinfo")
                if await rpc.call("getbestblockhash") == tip:
                    return mempool_stats(0, 0, entries.values()), core

    stats, core = node_run(read)
    assert (stats.count, stats.total_vsize, stats.total_fee) == pytest.approx(
        (core["size"], core["bytes"], btc_to_sats(core["total_fee"])), rel=0.01
    )  # the mempool moves between the two calls


def test_entries_match_getrawmempool():
    async def read(rpc: AsyncBitcoinRPC) -> tuple[list[MempoolEntry], list[MempoolEntry]]:
        with anyio.fail_after(120):
            entries = await fetch_mempool(rpc)
            cheapest = sorted(entries.values(), key=lambda e: e.feerate)[:3]  # won't be mined
            fetched = [
                MempoolEntry.from_rpc(e.txid, await rpc.call("getmempoolentry", e.txid))
                for e in cheapest
            ]
            return cheapest, fetched

    def static(e: MempoolEntry) -> tuple[Any, ...]:  # chunk fields change with descendants
        return e.txid, e.fee, e.vsize, e.weight, e.entry_time, e.entry_height

    cheapest, fetched = node_run(read)
    assert len(cheapest) == 3
    assert [static(e) for e in fetched] == [static(e) for e in cheapest]


SYNC_SECONDS = 5


def test_tracker_stays_in_exact_sync():
    """Apply events for a while, then check the txids against a getrawmempool snapshot
    (T, S): applying every event numbered below S must give exactly T, except for a tx
    that left after S and before its A event was applied (its getmempoolentry failed)."""

    async def track(rpc: AsyncBitcoinRPC) -> tuple[set[str], set[str], set[str]]:
        tracker = MempoolTracker(rpc)
        with anyio.fail_after(120):
            async with ZMQSubscriber(ZMQConfig.from_env(), [Topic.SEQUENCE]) as sub:
                msg = await sub.recv()  # as tracker.updates() starts
                await tracker.seed()
                event = SequenceEvent.parse(msg.body)
                await tracker.apply(event, 0)
                deadline = time.monotonic() + SYNC_SECONDS
                while time.monotonic() < deadline:
                    await tracker.apply(SequenceEvent.parse((await sub.recv()).body), 0)

                snapshot = await rpc.call("getrawmempool", False, True)
                while True:
                    event = SequenceEvent.parse((await sub.recv()).body)
                    if event.mempool_seq is None:  # a block: the snapshot may predate it
                        await tracker.apply(event, 0)
                        snapshot = await rpc.call("getrawmempool", False, True)
                    elif event.mempool_seq < snapshot["mempool_sequence"]:
                        await tracker.apply(event, 0)
                    else:
                        break
                assert sub.dropped.total() == 0
            tracked, txids = set(tracker.entries), set(snapshot["txids"])
            still_there = {t for t in txids - tracked if await tracker._entry(t) is not None}
        return tracked, txids, still_there

    tracked, txids, missing = node_run(track)
    assert tracked - txids == set()
    assert missing == set(), f"{len(missing)} of {len(txids)} txs untracked"
