"""Store block, fee and mempool data on disk with DataBuffer, then read it back.

Past blocks come over the node's REST interface (raw block + spent outputs, binary: far
cheaper than getblock's JSON; the node needs ``-rest``). ``follow`` tracks the mempool over
ZMQ ``sequence`` events (``MempoolTracker``) and, at each new block, stores the block, the
mempool stats just before it, the mempool's health and every transaction that left the
mempool. Every minute it also stores the node's own fee estimates, which need Bitcoin Core 32.
The node only keeps the current mempool, so mempool history exists only while ``follow`` runs.

    backfill START END ROOT   blocks START..END (inclusive): header, tx fees, fee stats;
                              heights already stored are skipped
        --jobs N              blocks in flight per process (default 8)
        --procs P             processes, each taking every P-th height (default 1)
        --threads T           threads instead (parallel only on free-threaded Python)
    follow ROOT               each new block, mempool stats, health and exits; fee estimates
        --count N             stop after N blocks
        --every S             fee estimates every S seconds (default 60) and at each block
    snapshot ROOT             every transaction waiting in the mempool, fee estimates, health
        --every S             again every S seconds, until Ctrl+C
    compact ROOT              merge each table's files into one (while nothing writes)
    show ROOT                 what's stored: row counts and the newest blocks

mempool_txs rows carry the height of the block whose interval the exit fell in: the
mining block, or the next block after a removal. mempool_stats.height is the block the
snapshot preceded, and fee_estimates.height the next block. When the node can't give an
estimate (mempool_policy needs a healthy mempool), that is logged as an error and gets no row;
everything else is still stored. Timings come from time.perf_counter (stage times are summed
over every task, so with --jobs they overlap).

Typical usage example:

    uv run python examples/store_blocks.py backfill 840000 840999 data/ --procs 8
    uv run python examples/store_blocks.py follow data/ --count 2
    uv run python examples/store_blocks.py compact data/
    uv run python examples/store_blocks.py show data/
"""

import argparse
import sys
import threading
import time
from collections import defaultdict
from collections.abc import Awaitable, Callable, Generator, Sequence
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import anyio
import polars as pl
import psutil

from satspuddle.block.block import Block
from satspuddle.block.fees import block_fee_stats, spent_values, tx_fees
from satspuddle.mempool.estimates import (
    ESTIMATES,
    EstimateUnavailable,
    fee_estimate,
    mempool_health,
    mempool_share,
)
from satspuddle.mempool.mempool import fetch_mempool
from satspuddle.mempool.tracker import MempoolTracker
from satspuddle.utils.log import get_logger
from satspuddle.utils.rpc import AsyncBitcoinRPC, RPCConfig
from satspuddle.utils.storage import (
    DataBuffer,
    Table,
    compact,
    load_blocks,
    load_table,
    stored_heights,
)
from satspuddle.utils.zmq_client import Topic, ZMQConfig, ZMQSubscriber

log = get_logger("store_blocks")

type Times = defaultdict[str, float]  # seconds per stage

PROGRESS_EVERY = 1000  # heights between progress lines, without --verbose
SHOW_COLUMNS = (  # from load_blocks; the mempool ones only once follow has run
    "height",
    "tx_count",
    "total_fee",
    "avg_feerate",
    "mempool_count",
    "mempool_feerate_percentiles",
    "health_%",
)


@contextmanager
def timed(times: Times, stage: str) -> Generator[None]:
    """Add the time spent in the with-block to times[stage]."""
    start = time.perf_counter()
    try:
        yield
    finally:
        times[stage] += time.perf_counter() - start


def fmt(times: Times) -> str:
    return ", ".join(f"{stage} {seconds * 1000:.0f} ms" for stage, seconds in times.items())


async def store_block(
    rpc: AsyncBitcoinRPC,
    buffer: DataBuffer,
    height: int,
    block_hash: str,
    times: Times,
    block: Block | None = None,
) -> None:
    """Queue one block's header row, per-tx fees and fee stats; fetches it unless given."""
    if block is None:
        with timed(times, "fetch"):
            raw = await rpc.rest(f"block/{block_hash}.bin")
        with timed(times, "parse"):
            block = Block.deserialize(raw)
    with timed(times, "fetch"):
        spent = await rpc.rest(f"spenttxouts/{block_hash}.bin")
    with timed(times, "fees"):
        fees = tx_fees(block, spent_values(spent))
        stats = block_fee_stats(height, fees)
    with timed(times, "queue"):  # building the DataFrames, then waiting for room
        buffer.put(Table.BLOCKS, [block], height=height)
        buffer.put(Table.TX_FEES, fees, height=height)
        buffer.put(Table.BLOCK_FEES, [stats])


async def backfill(buffer: DataBuffer, heights: Sequence[int], jobs: int, verbose: bool) -> Times:
    """Store every height, jobs at a time; returns the summed stage times."""
    totals: Times = defaultdict(float)
    todo = iter(heights)  # shared: each height goes to exactly one worker

    async def worker(rpc: AsyncBitcoinRPC) -> None:
        for height in todo:
            times: Times = defaultdict(float)
            with timed(times, "fetch"):
                block_hash = await rpc.call("getblockhash", height)
            await store_block(rpc, buffer, height, block_hash, times)
            for stage, seconds in times.items():
                totals[stage] += seconds
            if verbose:
                print(f"queued block {height}: {fmt(times)}")
            elif height % PROGRESS_EVERY == 0:
                print(f"at height {height:,}")

    async with AsyncBitcoinRPC(RPCConfig.from_env()) as rpc, anyio.create_task_group() as tg:
        for _ in range(jobs):
            tg.start_soon(worker, rpc)
    return totals


async def store_estimates(
    rpc: AsyncBitcoinRPC, buffer: DataBuffer, height: int, taken: int
) -> None:
    """Queue what each estimator says about the next block, height; log those that can't."""
    estimates, errors = [], set()
    for estimator, target in ESTIMATES:
        try:
            estimates.append(await fee_estimate(rpc, estimator, target))
        except EstimateUnavailable as e:
            errors.add(str(e))
    for error in errors:
        log.error("no fee estimate: %s", error)
    buffer.put(Table.FEE_ESTIMATES, estimates, height=height, time=taken)


async def sample_estimates(rpc: AsyncBitcoinRPC, buffer: DataBuffer, every: float) -> None:
    """Store the fee estimates again and again: they change between blocks too."""
    while True:
        height = await rpc.call("getblockcount") + 1
        await store_estimates(rpc, buffer, height, int(time.time()))
        await anyio.sleep(every)


async def follow(buffer: DataBuffer, count: int | None, every: float) -> None:
    async with AsyncBitcoinRPC(RPCConfig.from_env()) as rpc:
        buffer.put(Table.MEMPOOL_HEALTH, await mempool_health(rpc))  # raises before Core 32
        async with anyio.create_task_group() as tg:
            tg.start_soon(sample_estimates, rpc, buffer, every)
            await follow_blocks(rpc, buffer, count)
            tg.cancel_scope.cancel()


async def follow_blocks(rpc: AsyncBitcoinRPC, buffer: DataBuffer, count: int | None) -> None:
    async with ZMQSubscriber(ZMQConfig.from_env(), [Topic.SEQUENCE]) as sub:
        tracker = MempoolTracker(rpc)
        print("tracking the mempool; a block every ~10 minutes (Ctrl+C stops and saves)")
        seen = 0
        try:
            async for update in tracker.updates(sub):
                times: Times = defaultdict(float)
                block_hash = update.block.id()
                await store_block(rpc, buffer, update.height, block_hash, times, update.block)
                await store_estimates(rpc, buffer, update.height + 1, int(time.time()))
                health = await mempool_health(rpc)
                buffer.put(Table.MEMPOOL_HEALTH, health)
                buffer.put(Table.MEMPOOL_TXS, update.exits, height=update.height)
                mempool = "mempool not in sync yet"
                if (stats := update.stats) is not None:
                    buffer.put(Table.MEMPOOL_STATS, [stats])
                    median = stats.feerate_percentiles[2]
                    mempool = f"{stats.count:,} mempool txs, median {median:.2f} sat/vB"
                mined = sum(e.mined for e in update.exits)
                removed = len(update.exits) - mined
                print(
                    f"block {update.height}: {mempool}; {mined:,} mined, {removed:,} removed;"
                    f" mempool health {mempool_share(health):.0%}; {fmt(times)}"
                )
                seen += 1
                if count is not None and seen >= count:
                    return
        finally:  # exits since the last block belong to the next one
            buffer.put(Table.MEMPOOL_TXS, tracker.take_exits(), height=tracker.height + 1)


async def snapshot(root: Path, every: float | None) -> None:
    """Save every waiting transaction and the fee estimates, once or every few seconds."""
    buffer = DataBuffer()
    async with AsyncBitcoinRPC(RPCConfig.from_env()) as rpc:
        while True:
            start = time.perf_counter()
            height = await rpc.call("getblockcount") + 1  # the next block, as in mempool_stats
            taken = int(time.time())
            buffer.put(Table.MEMPOOL_HEALTH, await mempool_health(rpc))  # raises before Core 32
            await store_estimates(rpc, buffer, height, taken)
            entries = await fetch_mempool(rpc)
            buffer.put(Table.MEMPOOL, list(entries.values()), height=height, time=taken)
            buffer.flush(root)
            elapsed = time.perf_counter() - start
            print(f"saved {len(entries):,} waiting transactions in {elapsed:.1f}s")
            if every is None:
                return
            await anyio.sleep(max(every - elapsed, 0))


def compact_all(root: Path) -> None:
    for table in Table:
        files = len(list((root / table).glob("*.arrow")))
        if (path := compact(root, table)) is None:
            print(f"{table}: {files} file(s), nothing to merge")
        else:
            print(f"{table}: merged {files} files into {path.name}")


def show(root: Path) -> None:
    for table in Table:
        files = list((root / table).glob("*.arrow"))
        if not files:
            print(f"{table}: nothing stored yet")
            continue
        start = time.perf_counter()
        rows = load_table(root, table).select(pl.len()).collect().item()
        elapsed = time.perf_counter() - start
        mib = sum(f.stat().st_size for f in files) / 2**20
        print(
            f"{table}: {rows:,} rows from {len(files)} files ({mib:.1f} MiB)"
            f" counted in {elapsed * 1000:.0f} ms"
        )
        if table is Table.FEE_ESTIMATES:
            show_estimates(root)
    if not (heights := stored_heights(root)):
        return
    print(f"\n{len(heights):,} blocks stored, heights {min(heights):,} to {max(heights):,}")
    start = time.perf_counter()
    newest = load_blocks(root).tail(5).collect()
    print(f"newest blocks, read in {(time.perf_counter() - start) * 1000:.0f} ms:")
    if "mempool_txs_weight" in newest.columns:
        health = 100 * pl.col("mempool_txs_weight") / pl.col("total_weight")
        newest = newest.with_columns(health.round(1).alias("health_%"))
    print(newest.select(c for c in SHOW_COLUMNS if c in newest.columns))


def show_estimates(root: Path) -> None:
    """The newest answers of both estimators."""
    estimates = load_table(root, Table.FEE_ESTIMATES)
    newest = estimates.filter(pl.col("time") == pl.col("time").max()).collect()
    print("newest fee estimates, in sat/vB (height is the next block):")
    print(newest.with_columns(pl.from_epoch("time").dt.replace_time_zone("UTC")))


def run_with_writer[T](
    root: Path, producer: Callable[..., Awaitable[T]], *args: Any, max_bytes: int | None = None
) -> T | None:
    """Run an async producer while a writer thread saves what it queues; return its result."""
    result = None
    with DataBuffer(max_bytes) as buffer:
        writer = threading.Thread(target=buffer.run, args=(root,), kwargs={"max_delay": 10.0})
        writer.start()
        try:
            result = anyio.run(producer, buffer, *args)
        except KeyboardInterrupt:
            print("stopping")
    writer.join()  # the buffer is closed: the writer saves what's left and returns
    return result


def backfill_shard(
    root: Path, heights: Sequence[int], jobs: int, verbose: bool, max_bytes: int
) -> Times:
    """One process's share of a backfill, with its own buffer and writer."""
    times = run_with_writer(root, backfill, heights, jobs, verbose, max_bytes=max_bytes)
    return times if times is not None else defaultdict(float)  # None: interrupted


def run_backfill(
    root: Path, heights: range, jobs: int, procs: int, threads: int, verbose: bool
) -> None:
    """Backfill heights in procs processes or threads threads (one of them is 1)."""
    stored = stored_heights(root)
    todo = [height for height in heights if height not in stored]
    print(f"skipping {len(heights) - len(todo):,} stored heights")
    if not todo:
        return
    workers = max(procs, threads)
    kind = "threads" if threads > 1 else "procs"  # threads run in parallel only without the GIL
    max_bytes = psutil.virtual_memory().available // (4 * workers)  # a quarter of RAM, shared
    began = time.perf_counter()
    if workers == 1:
        results = [backfill_shard(root, todo, jobs, verbose, max_bytes)]
    else:
        pool_type = ThreadPoolExecutor if threads > 1 else ProcessPoolExecutor
        with pool_type(workers) as pool:
            futures = [  # interleaved shards: block sizes grow with height
                pool.submit(backfill_shard, root, todo[i::workers], jobs, verbose, max_bytes)
                for i in range(workers)
            ]
            results = [future.result() for future in futures]
    elapsed = time.perf_counter() - began

    totals: Times = defaultdict(float)
    for times in results:
        for stage, seconds in times.items():
            totals[stage] += seconds
    summed = sum(totals.values()) or 1.0
    blocks = len(todo)
    print(
        f"\n{blocks:,} blocks in {elapsed:.2f}s ({blocks / elapsed:.1f} blocks/s;"
        f" {workers} {kind} x {jobs} jobs, GIL {'on' if sys._is_gil_enabled() else 'off'}),"
        f" saved to {root}/"
    )
    for stage, seconds in sorted(totals.items(), key=lambda item: -item[1]):
        print(f"  {stage:<8}{seconds:9.2f}s  {seconds / summed:6.1%} of task time")


def main() -> None:
    pl.Config.set_tbl_cols(8).set_tbl_rows(10)
    parser = argparse.ArgumentParser(description="Store block, fee and mempool data on disk.")
    modes = parser.add_subparsers(dest="mode", required=True)
    p = modes.add_parser("backfill", help="store past blocks over REST")
    p.add_argument("start", type=int)
    p.add_argument("end", type=int)
    p.add_argument("root", type=Path)
    p.add_argument("--jobs", "-j", type=int, default=8, help="blocks in flight per process")
    workers = p.add_mutually_exclusive_group()
    workers.add_argument("--procs", "-p", type=int, default=1, help="processes, each a share")
    workers.add_argument("--threads", "-t", type=int, default=1, help="threads, each a share")
    p.add_argument("-v", "--verbose", action="store_true", help="one timing line per block")
    p = modes.add_parser("follow", help="store new blocks, mempool stats and exits over ZMQ")
    p.add_argument("root", type=Path)
    p.add_argument("--count", type=int, help="stop after this many blocks")
    p.add_argument("--every", type=float, default=60.0, help="seconds between fee estimates")
    p = modes.add_parser("snapshot", help="store the whole mempool and the fee estimates")
    p.add_argument("root", type=Path)
    p.add_argument("--every", type=float, help="seconds between snapshots; default: just one")
    p = modes.add_parser("compact", help="merge each table's files into one")
    p.add_argument("root", type=Path)
    p = modes.add_parser("show", help="read back what's stored")
    p.add_argument("root", type=Path)
    args = parser.parse_args()

    match args.mode:
        case "backfill":
            heights = range(args.start, args.end + 1)
            run_backfill(args.root, heights, args.jobs, args.procs, args.threads, args.verbose)
        case "follow":
            run_with_writer(args.root, follow, args.count, args.every)
        case "snapshot":
            try:
                anyio.run(snapshot, args.root, args.every)
            except KeyboardInterrupt:
                print("stopping")
        case "compact":
            compact_all(args.root)
        case "show":
            show(args.root)


if __name__ == "__main__":
    main()
