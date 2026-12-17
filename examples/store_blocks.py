"""Store block, fee and mempool data on disk with DataBuffer, then read it back.

Past blocks come over the node's REST interface (raw block + spent outputs, binary: far
cheaper than getblock's JSON; the node needs ``-rest``). New blocks need ZMQ: ``follow``
waits for each one, stores it and snapshots the mempool. The node only keeps the current
mempool, so mempool history exists only for the time ``follow`` has been running.

    backfill START END ROOT   blocks START..END (inclusive): header, tx fees, fee stats
        --jobs N              blocks in flight per process (default 8)
        --procs P             processes, each taking every P-th height (default 1)
    follow ROOT               each new block as it arrives, plus a mempool snapshot
    show ROOT                 what's stored: row counts and a few rows per table

Timings come from time.perf_counter: blocks per second and where the time went (stage
times are summed over every task, so with --jobs they overlap); ``show`` times each read.

Typical usage example:

    uv run python examples/store_blocks.py backfill 840000 840999 data/ --procs 8
    uv run python examples/store_blocks.py follow data/ --count 2
    uv run python examples/store_blocks.py show data/
"""

import argparse
import threading
import time
from collections import defaultdict
from collections.abc import Awaitable, Callable, Generator
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import anyio
import polars as pl
import psutil

from btc.block.block import Block
from btc.block.fees import block_fee_stats, spent_values, tx_fees
from btc.utils.rpc import AsyncBitcoinRPC, RPCConfig
from btc.utils.storage import DataBuffer, Table, load_table
from btc.utils.zmq_client import Topic, ZMQConfig, ZMQSubscriber

type Times = defaultdict[str, float]  # seconds per stage

PROGRESS_EVERY = 1000  # heights between progress lines, without --verbose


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
    raw: bytes | None = None,
) -> None:
    """Queue one block's header row, per-tx fees and fee stats; fetches it unless raw given."""
    with timed(times, "fetch"):
        if raw is None:
            raw = await rpc.rest(f"block/{block_hash}.bin")
        spent = await rpc.rest(f"spenttxouts/{block_hash}.bin")
    with timed(times, "parse"):
        block = Block.deserialize(raw)
    with timed(times, "fees"):
        fees = tx_fees(block, spent_values(spent))
        stats = block_fee_stats(height, fees)
    with timed(times, "queue"):  # building the DataFrames, then waiting for room
        buffer.put(Table.BLOCKS, [block], height=height)
        buffer.put(Table.TX_FEES, fees, height=height)
        buffer.put(Table.BLOCK_FEES, [stats])


async def store_mempool(rpc: AsyncBitcoinRPC, buffer: DataBuffer, height: int, times: Times) -> int:
    """Queue a snapshot of every waiting transaction; returns how many there were."""
    with timed(times, "mempool rpc"):
        entries = await rpc.call("getrawmempool", True)
    with timed(times, "mempool queue"):
        rows = [{"txid": txid, **entry} for txid, entry in entries.items()]
        buffer.put(Table.MEMPOOL, rows, snapshot_time=int(time.time()), tip_height=height)
    return len(rows)


async def backfill(buffer: DataBuffer, heights: range, jobs: int, verbose: bool) -> Times:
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


async def follow(buffer: DataBuffer, count: int | None) -> None:
    async with (
        AsyncBitcoinRPC(RPCConfig.from_env()) as rpc,
        ZMQSubscriber(ZMQConfig.from_env(), [Topic.RAWBLOCK]) as sub,
    ):
        print("waiting for blocks (one every ~10 minutes; Ctrl+C stops and saves)")
        seen = 0
        async for msg in sub:
            times: Times = defaultdict(float)
            block_hash = Block.deserialize(msg.body).id()
            height = (await rpc.call("getblockheader", block_hash))["height"]
            await store_block(rpc, buffer, height, block_hash, times, raw=msg.body)
            waiting = await store_mempool(rpc, buffer, height, times)
            print(f"queued block {height} and a snapshot of {waiting} mempool txs: {fmt(times)}")
            seen += 1
            if count is not None and seen >= count:
                return


def show(root: Path) -> None:
    for table in Table:
        files = list((root / table).glob("*.arrow"))
        if not files:
            print(f"{table}: nothing stored yet\n")
            continue
        start = time.perf_counter()
        frame = load_table(root, table).collect()
        elapsed = time.perf_counter() - start
        mib = sum(f.stat().st_size for f in files) / 2**20
        print(
            f"{table}: {frame.height:,} rows from {len(files)} files ({mib:.1f} MiB)"
            f" read in {elapsed * 1000:.0f} ms"
        )
        print(frame.head(3), end="\n\n")
    if any((root / Table.BLOCK_FEES).glob("*.arrow")):
        print("fees per block, newest first:")
        print(
            load_table(root, Table.BLOCK_FEES)
            .select("height", "tx_count", "total_fee", "avg_feerate", "feerate_percentiles")
            .sort("height", descending=True)
            .head(5)
            .collect()
        )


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


def backfill_shard(root: Path, heights: range, jobs: int, verbose: bool, max_bytes: int) -> Times:
    """One process's share of a backfill, with its own buffer and writer."""
    return run_with_writer(root, backfill, heights, jobs, verbose, max_bytes=max_bytes) or (
        defaultdict(float)
    )


def run_backfill(root: Path, heights: range, jobs: int, procs: int, verbose: bool) -> None:
    max_bytes = psutil.virtual_memory().available // (4 * procs)  # a quarter of RAM, shared
    began = time.perf_counter()
    if procs == 1:
        results = [backfill_shard(root, heights, jobs, verbose, max_bytes)]
    else:
        with ProcessPoolExecutor(procs) as pool:
            futures = [  # interleaved shards: block sizes grow with height
                pool.submit(backfill_shard, root, heights[i::procs], jobs, verbose, max_bytes)
                for i in range(procs)
            ]
            results = [future.result() for future in futures]
    elapsed = time.perf_counter() - began

    totals: Times = defaultdict(float)
    for times in results:
        for stage, seconds in times.items():
            totals[stage] += seconds
    summed = sum(totals.values()) or 1.0
    blocks = len(heights)
    print(
        f"\n{blocks:,} blocks in {elapsed:.2f}s ({blocks / elapsed:.1f} blocks/s;"
        f" {procs} procs x {jobs} jobs), saved to {root}/"
    )
    for stage, seconds in sorted(totals.items(), key=lambda item: -item[1]):
        print(f"  {stage:<8}{seconds:9.2f}s  {seconds / summed:6.1%} of task time")


def main() -> None:
    pl.Config.set_tbl_cols(8)
    parser = argparse.ArgumentParser(description="Store block, fee and mempool data on disk.")
    modes = parser.add_subparsers(dest="mode", required=True)
    p = modes.add_parser("backfill", help="store past blocks over REST")
    p.add_argument("start", type=int)
    p.add_argument("end", type=int)
    p.add_argument("root", type=Path)
    p.add_argument("--jobs", "-j", type=int, default=8, help="blocks in flight per process")
    p.add_argument("--procs", "-p", type=int, default=1, help="processes, each a share of heights")
    p.add_argument("-v", "--verbose", action="store_true", help="one timing line per block")
    p = modes.add_parser("follow", help="store new blocks and mempool snapshots over ZMQ")
    p.add_argument("root", type=Path)
    p.add_argument("--count", type=int, help="stop after this many blocks")
    p = modes.add_parser("show", help="read back what's stored")
    p.add_argument("root", type=Path)
    args = parser.parse_args()

    match args.mode:
        case "backfill":
            heights = range(args.start, args.end + 1)
            run_backfill(args.root, heights, args.jobs, args.procs, args.verbose)
        case "follow":
            run_with_writer(args.root, follow, args.count)
        case "show":
            show(args.root)


if __name__ == "__main__":
    main()
