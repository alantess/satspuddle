"""Benchmark every way of getting blocks (RPC, ZMQ, REST, the C++ core) and chart them.

Draws two charts in docs/ from docs/block_speed.json:
    parse_speed.png       blocks per second: fetch a block, parse it, compute every txid and weight
    read_write_speed.png  MB per second: raw blocks into memory, and fee rows into tables;
                          for C++, core_stages.cpp times these two steps on their own

The methods are timed on the same block range: the slow ones on blocks spread evenly over it, the
C++ core on all of it. A warm-up pass loads everything into the OS's cache first, so no method
waits for the drive. It drops the block files from the cache before that, so every run starts the
same. The node sends a block over ZMQ only when one is mined, so the same blocks are replayed
through ZMQSubscriber from another process.

Needs the node's block files on this machine, a node with ``-rest`` for RPC and REST (here or on
another machine, as the BTC_RPC_* environment says; the charts tell which), and the C++ core,
which ``uv sync`` builds.

Typical usage example:

    uv run python benchmarks/block_speed_chart.py         # about 4 minutes
    uv run python benchmarks/block_speed_chart.py --plot  # redraw from docs/block_speed.json
"""

import argparse
import json
import multiprocessing as mp
import os
import statistics
import subprocess
import tempfile
import time
from collections.abc import Awaitable, Callable, Iterable, Sequence
from multiprocessing.connection import Connection
from multiprocessing.synchronize import Barrier
from pathlib import Path

import anyio
import matplotlib.pyplot as plt
import polars as pl
import psutil
import zmq
from matplotlib.axes import Axes
from matplotlib.patches import Patch

from satspuddle.block.block import Block
from satspuddle.block.fees import TxFee
from satspuddle.utils.rpc import AsyncBitcoinRPC, RPCConfig
from satspuddle.utils.storage import DataBuffer, Table
from satspuddle.utils.zmq_client import Topic, ZMQConfig, ZMQSubscriber

REPO = Path(__file__).resolve().parent.parent
DOCS = REPO / "docs"
RESULTS = DOCS / "block_speed.json"
PROCS = THREADS = 16
MB = 1e6

type Fetch = Callable[[AsyncBitcoinRPC, str], Awaitable[bytes]]
type Timing = dict[str, float]  # seconds, plus the blocks or rows and the bytes handled

# The same dark theme as backfill_chart.py.
SURFACE, TEXT, TEXT_2, GRID = "#191919", "#efefef", "#9c9c9c", "#2e2e2e"
PYTHON, CPP, BOTH = "#338ced", "#e76624", "#9c9c9c"


def parse(raw: bytes) -> None:
    """What every method must do with a block."""
    for tx in Block.deserialize(raw).transactions:
        tx.id()
        tx.weight()


def skip(_raw: bytes) -> None:
    """Instead of parse, to time only the reading."""


async def fetch_rpc(rpc: AsyncBitcoinRPC, block_hash: str) -> bytes:
    return bytes.fromhex(await rpc.call("getblock", block_hash, 0))


async def fetch_rest(rpc: AsyncBitcoinRPC, block_hash: str) -> bytes:
    return await rpc.rest(f"block/{block_hash}.bin")


def node_place() -> str:
    local = RPCConfig.from_env().host in ("127.0.0.1", "localhost", "::1")
    return "on this machine" if local else "on another machine, over the LAN"


def timing(start: float, count: int, size: int) -> Timing:
    return {"seconds": time.perf_counter() - start, "count": count, "bytes": size}


async def get_hashes(heights: Iterable[int]) -> list[str]:
    async with AsyncBitcoinRPC(RPCConfig.from_env()) as rpc:
        return [await rpc.call("getblockhash", height) for height in heights]


async def get_blocks(hashes: Sequence[str]) -> list[bytes]:
    async with AsyncBitcoinRPC(RPCConfig.from_env()) as rpc:
        return [await fetch_rest(rpc, block_hash) for block_hash in hashes]


async def time_node(fetch: Fetch, hashes: Sequence[str], work: Callable[[bytes], None]) -> Timing:
    """One request at a time, over RPC or REST."""
    async with AsyncBitcoinRPC(RPCConfig.from_env()) as rpc:
        await fetch(rpc, hashes[0])  # connects
        size = 0
        start = time.perf_counter()
        for block_hash in hashes:
            raw = await fetch(rpc, block_hash)
            work(raw)
            size += len(raw)
        return timing(start, len(hashes), size)


def _rest_worker(hashes: Sequence[str], barrier: Barrier, results: mp.SimpleQueue) -> None:
    async def run() -> tuple[float, float, int]:
        async with AsyncBitcoinRPC(RPCConfig.from_env()) as rpc:
            await fetch_rest(rpc, hashes[0])
            barrier.wait()  # every process is up: starting Python isn't timed
            start = time.perf_counter()
            size = 0
            for block_hash in hashes:
                raw = await fetch_rest(rpc, block_hash)
                parse(raw)
                size += len(raw)
            return start, time.perf_counter(), size

    results.put(anyio.run(run))


def time_rest_procs(hashes: Sequence[str]) -> Timing:
    """PROCS processes, each taking every PROCS-th block."""
    barrier, results = mp.Barrier(PROCS), mp.SimpleQueue()
    workers = [
        mp.Process(target=_rest_worker, args=(hashes[i::PROCS], barrier, results))
        for i in range(PROCS)
    ]
    for worker in workers:
        worker.start()
    starts, ends, sizes = zip(*(results.get() for _ in workers), strict=True)
    for worker in workers:
        worker.join()
    return {"seconds": max(ends) - min(starts), "count": len(hashes), "bytes": sum(sizes)}


def _publish(blocks: Sequence[bytes], pipe: Connection) -> None:
    """Send blocks the way the node does: topic, body, message counter."""
    with zmq.Context() as context, context.socket(zmq.PUB) as socket:
        socket.setsockopt(zmq.SNDHWM, 0)  # queue everything, drop nothing
        pipe.send(socket.bind_to_random_port("tcp://127.0.0.1"))
        pipe.recv()  # the subscriber is connected
        for i, raw in enumerate(blocks):
            socket.send_multipart([b"rawblock", raw, i.to_bytes(4, "little")])
        pipe.recv()  # it has everything


async def _time_subscriber(port: int, pipe: Connection, count: int, work: Callable) -> Timing:
    config = ZMQConfig({Topic.RAWBLOCK: f"tcp://127.0.0.1:{port}"})
    async with ZMQSubscriber(config, [Topic.RAWBLOCK]) as subscriber:
        await anyio.sleep(0.5)  # until then, the publisher may not know about the subscription
        size = 0
        with anyio.fail_after(300):
            start = time.perf_counter()
            pipe.send("go")
            for _ in range(count):
                message = await subscriber.recv()
                work(message.body)
                size += len(message.body)
            result = timing(start, count, size)
    pipe.send("done")
    return result


def time_zmq(blocks: Sequence[bytes], work: Callable[[bytes], None]) -> Timing:
    """Blocks pushed by another process and received with our ZMQSubscriber."""
    pipe, child_pipe = mp.Pipe()
    publisher = mp.Process(target=_publish, args=(blocks, child_pipe), daemon=True)
    publisher.start()
    result = anyio.run(_time_subscriber, pipe.recv(), pipe, len(blocks), work)
    publisher.join()
    return result


def drop_cache(blocks_dir: Path) -> None:
    """Make the OS forget the block files: how they got into its cache changes the read speed."""
    for path in blocks_dir.glob("blk*.dat"):
        with path.open("rb") as file:
            os.posix_fadvise(file.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)


def time_core(blocks_dir: Path, heights: range, threads: int) -> dict[str, Timing]:
    """The C++ core, up to Polars tables: always the whole job, fees included."""
    from satspuddle.satspuddle_core import BlockPipeline  # here: --plot works without it

    start = time.perf_counter()
    with BlockPipeline(blocks_dir, heights, threads=threads) as pipeline:
        index = time.perf_counter() - start
        start = time.perf_counter()
        tables = []
        handover = 0.0  # turning the C++ fee tables into Polars ones
        for batch in pipeline:
            blocks = pl.DataFrame(batch.blocks)
            before = time.perf_counter()
            fees = pl.DataFrame(batch.tx_fees)
            handover += time.perf_counter() - before
            tables.append((blocks, fees))
        seconds = time.perf_counter() - start
    blocks = pl.concat(table for table, _ in tables)
    if blocks.height != len(heights):
        raise RuntimeError(f"the C++ core loaded {blocks.height} of {len(heights)} blocks")
    rows = sum(fees.height for _, fees in tables)
    size = sum(fees.estimated_size() for _, fees in tables)
    return {
        "blocks": {"seconds": seconds, "count": blocks.height, "bytes": blocks["size"].sum()},
        "handover": {"seconds": handover, "count": rows, "bytes": size},
        "index": {"seconds": index, "count": 1, "bytes": 0},
    }


def build_stages() -> Path:
    """Compile core_stages.cpp in build/dev, with the same options as the module."""
    build = REPO / "build/dev"
    if not (build / "build.ninja").exists():
        subprocess.run(["cmake", "-S", REPO / "core", "-B", build, "-G", "Ninja"], check=True)
    subprocess.run(["cmake", "--build", build, "--target", "core_stages"], check=True)
    return build / "tools/core_stages"


def time_stages(
    program: Path, blocks_dir: Path, heights: range, threads: int, handover: Timing
) -> tuple[Timing, Timing]:
    """The C++ core's read and write steps alone; write includes the handover to Polars."""
    args = [program, blocks_dir, heights.start, len(heights), threads]
    done = subprocess.run(list(map(str, args)), check=True, capture_output=True, text=True)
    (_, read_seconds, size), (_, write_seconds, rows) = map(str.split, done.stdout.splitlines())
    if int(rows) != handover["count"]:
        raise RuntimeError(f"core_stages built {rows} rows, the pipeline {handover['count']}")
    read = {"seconds": float(read_seconds), "count": len(heights), "bytes": int(size)}
    return read, handover | {"seconds": float(write_seconds) + handover["seconds"]}


def fee_rows(blocks_dir: Path, heights: Sequence[int]) -> dict[int, list[TxFee]]:
    """Each block's fees as Python objects, the way tx_fees returns them."""
    from satspuddle.satspuddle_core import BlockPipeline

    with BlockPipeline(blocks_dir, heights) as pipeline:
        fees = pl.concat(pl.DataFrame(batch.tx_fees) for batch in pipeline)
    rows: dict[int, list[TxFee]] = {}
    for height, txid, fee, weight in fees.iter_rows():
        rows.setdefault(height, []).append(TxFee(txid, fee, weight))
    return rows


def time_storage(rows: dict[int, list[TxFee]], folder: Path) -> tuple[Timing, Timing]:
    """Python rows into tables in memory, then those tables into a file on the drive."""
    count = sum(map(len, rows.values()))
    buffer = DataBuffer()
    start = time.perf_counter()
    for height, fees in rows.items():
        buffer.put(Table.TX_FEES, fees, height=height)
    put = timing(start, count, buffer.total_bytes)
    with tempfile.TemporaryDirectory(dir=folder) as root:
        start = time.perf_counter()
        [path] = buffer.flush(root)
        with path.open("rb+") as file:
            os.fsync(file.fileno())  # wait until the drive has it
        return put, timing(start, count, path.stat().st_size)


def median(runs: Sequence[Timing]) -> Timing:
    """The run with the median speed."""
    return sorted(runs, key=lambda run: run["count"] / run["seconds"])[len(runs) // 2]


def run_all(
    program: Path, blocks_dir: Path, start: int, count: int, sample: int, repeat: int
) -> dict:
    """Time every method repeat times; program is the compiled core_stages.cpp."""
    heights = range(start, start + count)
    few = heights[:: count // sample][:sample]
    many = heights[:: max(count // (PROCS * sample // 2), 1)]  # enough to keep PROCS busy
    few_hashes, many_hashes = anyio.run(get_hashes, few), anyio.run(get_hashes, many)

    print("warm-up (loads the blocks into the OS's cache)")
    drop_cache(blocks_dir)
    time_core(blocks_dir, heights, THREADS)
    time_rest_procs(many_hashes)
    few_blocks = anyio.run(get_blocks, few_hashes)
    rows = fee_rows(blocks_dir, few)
    folder = REPO / "data"  # gitignored, and on the drive: /tmp may be in memory
    folder.mkdir(exist_ok=True)

    runs: dict[str, dict[str, list[Timing]]] = {"parse": {}, "read": {}, "write": {}}

    def add(chart: str, name: str, result: Timing) -> None:
        runs[chart].setdefault(name, []).append(result)
        rate, speed = (result[k] / result["seconds"] for k in ("count", "bytes"))
        print(f"  {chart:<6}{name:<12}{rate:>14,.1f}/s {speed / MB:>10,.1f} MB/s")

    index = []
    for i in range(repeat):
        print(f"run {i + 1} of {repeat}")
        for chart, work in (("parse", parse), ("read", skip)):
            add(chart, "rpc", anyio.run(time_node, fetch_rpc, few_hashes, work))
            add(chart, "zmq", time_zmq(few_blocks, work))
            add(chart, "rest", anyio.run(time_node, fetch_rest, few_hashes, work))
        add("parse", "rest_procs", time_rest_procs(many_hashes))
        for name, threads in (("core", 1), ("core_threads", THREADS)):
            result = time_core(blocks_dir, heights, threads)
            add("parse", name, result["blocks"])
            read, write = time_stages(program, blocks_dir, heights, threads, result["handover"])
            add("read", name, read)
            add("write", name, write)
        index.append(result["index"]["seconds"])
        put, saved = time_storage(rows, folder)
        add("write", "python", put)
        add("write", "drive", saved)

    cpu = next(
        line.split(":", 1)[1].strip()
        for line in Path("/proc/cpuinfo").read_text().splitlines()
        if line.startswith("model name")
    )
    return {
        "machine": f"{cpu} ({psutil.cpu_count(logical=False)} cores)",
        "node": node_place(),
        "date": time.strftime("%Y-%m-%d"),
        "blocks": [start, start + count - 1],
        "sample": sample,
        "repeat": repeat,
        "index_seconds": statistics.median(index),
        "charts": {
            chart: {name: median(results) for name, results in methods.items()}
            for chart, methods in runs.items()
        },
    }


def short_time(seconds: float) -> str:
    for unit, scale in (("s", 1), ("ms", 1e3), ("µs", 1e6)):
        if seconds * scale >= 1:
            return f"{seconds * scale:.3g} {unit}"
    return f"{seconds * 1e9:.3g} ns"


def times_faster(ratio: float) -> str:
    return f"{ratio:,.0f}x" if ratio >= 10 else f"{ratio:.1f}x"


def draw_bars(
    ax: Axes,
    methods: dict[str, Timing],
    names: dict[str, tuple[str, str]],
    *,
    unit: str,
    per: str,
    baseline: str,
) -> None:
    """One bar per method; right of the bars, its time per item and how much faster it is.

    Args:
        ax: Where to draw.
        methods: The timings; only those in names are drawn.
        names: Each method's label and the small text under it, from top to bottom.
        unit: What the bars show: "blocks/s" or "MB/s".
        per: What the time column counts: "block" or "row".
        baseline: What the first bar is called in "2x vs ...".
    """
    amount, scale = ("count", 1) if unit == "blocks/s" else ("bytes", MB)
    rates = [methods[name][amount] / scale / methods[name]["seconds"] for name in names]
    colors = [{"core": CPP, "drive": BOTH}.get(name.split("_")[0], PYTHON) for name in names]
    ax.barh(range(len(names)), rates, height=0.5, color=colors)
    ax.set_xlim(0, max(rates) * 1.25)  # room for the longest bar's label
    ax.set_ylim(len(names) - 0.5, -0.95)

    side = ax.get_yaxis_transform()  # x in axes widths, y in bars
    for x, title in ((1.15, f"time per {per}"), (1.33, f"vs {baseline}")):
        ax.text(x, -0.8, title, transform=side, ha="right", color=TEXT_2, fontsize=10.5)
    for y, (name, rate) in enumerate(zip(names, rates, strict=True)):
        label, detail = names[name]
        seconds = methods[name]["seconds"] / methods[name]["count"]
        ax.text(-0.015, y - 0.15, label, transform=side, ha="right", va="center", fontsize=12)
        ax.text(-0.015, y + 0.2, detail, transform=side, ha="right", va="center",
                color=TEXT_2, fontsize=9.5)  # fmt: skip
        number = f"{rate:,.0f}" if rate >= 100 else f"{rate:.1f}"
        ax.annotate(f"{number} {unit}", (rate, y), xytext=(7, 0), textcoords="offset points",
                    va="center", fontsize=12, fontweight="bold")  # fmt: skip
        ax.text(1.15, y, short_time(seconds), transform=side, ha="right", va="center", fontsize=12)
        faster = "–" if name == "drive" else times_faster(rate / rates[0])  # another job
        ax.text(1.33, y, faster, transform=side, ha="right", va="center",
                fontsize=14, fontweight="bold")  # fmt: skip

    ax.set_yticks([])
    ax.xaxis.set_major_formatter(lambda value, _: f"{value:,.0f}")
    ax.xaxis.set_major_locator(plt.MaxNLocator(5))
    ax.grid(axis="x", color=GRID, lw=1)
    ax.set_axisbelow(True)
    ax.tick_params(length=0)
    for spine in ("top", "right", "bottom"):
        ax.spines[spine].set_visible(False)


def new_figure(
    height: float, rows: int, title: str, subtitle: str
) -> tuple[plt.Figure, list[Axes]]:
    plt.rcParams.update({
        "figure.facecolor": SURFACE, "axes.facecolor": SURFACE, "savefig.facecolor": SURFACE,
        "text.color": TEXT, "axes.labelcolor": TEXT_2, "xtick.color": TEXT_2,
        "axes.edgecolor": TEXT_2, "font.size": 11,
    })  # fmt: skip
    fig, axes = plt.subplots(rows, 1, figsize=(13, height), squeeze=False)
    fig.text(0.03, 1 - 0.42 / height, title, fontsize=18, fontweight="bold")
    fig.text(0.03, 1 - 0.75 / height, subtitle, fontsize=11.5, color=TEXT_2)
    legend = [Patch(color=PYTHON, label="Python"), Patch(color=CPP, label="C++ core")]
    fig.legend(handles=legend, loc="upper right", bbox_to_anchor=(0.975, 1 - 0.18 / height), ncols=2,
               frameon=False, fontsize=11.5)  # fmt: skip
    return fig, [ax for [ax] in axes]


def plot(results: dict) -> None:
    charts = results["charts"]
    first, last = results["blocks"]
    blocks = f"Blocks {first:,}–{last:,}"
    footer = f"{results['machine']} · {results['date']} · median of {results['repeat']} runs"
    cached = f"everything already in the OS's cache. RPC and REST: node {results['node']}"

    sources = {
        "rpc": ("RPC", "getblock, one at a time"),
        "rest": ("REST", "block.bin, one at a time"),
        "zmq": ("ZMQ", "rawblock, replayed"),
    }
    core = {
        "core": ("C++ core", "block files, 1 thread"),
        "core_threads": ("C++ core", f"block files, {THREADS} threads"),
    }
    procs = {"rest_procs": ("REST", f"{PROCS} processes")}

    height = 6.8
    fig, [ax] = new_figure(height, 1, "Parsing",
        "Get each block, parse it, and compute every transaction's id and weight."
        " Longer bars are faster.")  # fmt: skip
    draw_bars(
        ax, charts["parse"], sources | procs | core, unit="blocks/s", per="block", baseline="RPC"
    )
    ax.set_xlabel("blocks per second")
    fig.text(0.03, 0.22 / height,
        "Time per block is the average: total time / blocks.\n"
        "ZMQ blocks were replayed: a live node sends one only when it's mined."
        " The C++ core also computes every fee, which the others don't here.\n"
        f"Not counted: the {results['index_seconds']:.1f} s the C++ core needs once per run to"
        " find the blocks in the files.\n"
        f"{blocks}, {cached}.\n{footer}",
        color=TEXT_2, fontsize=9.5, linespacing=1.5)  # fmt: skip
    fig.subplots_adjust(left=0.2, right=0.77, top=1 - 1.0 / height, bottom=1.95 / height)
    save(fig, "parse_speed.png")

    height = 9.6
    fig, [read, write] = new_figure(height, 2, "How fast can we read and write?",
        "Megabytes per second, in and out of memory. Longer bars are faster.")  # fmt: skip
    draw_bars(read, charts["read"], sources | core, unit="MB/s", per="block", baseline="RPC")
    read.set_title("Read: raw blocks into memory", loc="left", x=-0.3, fontsize=14, pad=12)
    stores = {
        "python": ("Python rows", "to a table"),
        "core": ("C++ core", "to a table, 1 thread"),
        "core_threads": ("C++ core", f"to a table, {THREADS} threads"),
        "drive": ("Save to the drive", "same for both"),
    }
    draw_bars(write, charts["write"], stores, unit="MB/s", per="row", baseline="Python")
    write.set_title("Write: fee rows (one per transaction) into a table in memory", loc="left", x=-0.3,
                    fontsize=14, pad=12)  # fmt: skip
    write.set_xlabel("megabytes per second")
    fig.text(0.03, 0.22 / height,
        "Only the read or the write is timed, without parsing. Time per block or row is the"
        " average: total time / count.\n"
        "ZMQ: the blocks were replayed from another program's memory. A live node sends one only"
        " when it's mined, about every 10 minutes.\n"
        f"{blocks}, {cached}.\n{footer}",
        color=TEXT_2, fontsize=9.5, linespacing=1.5)  # fmt: skip
    fig.subplots_adjust(left=0.2, right=0.77, top=1 - 1.45 / height, bottom=1.75 / height,
                        hspace=0.32)  # fmt: skip
    save(fig, "read_write_speed.png")


def save(fig: plt.Figure, name: str) -> None:
    DOCS.mkdir(exist_ok=True)
    fig.savefig(DOCS / name, dpi=150)
    print(f"chart: {DOCS / name}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark reading and parsing blocks.")
    parser.add_argument("--blocks-dir", type=Path, default=Path.home() / ".bitcoin/blocks")
    parser.add_argument("--start", type=int, default=840_000)
    parser.add_argument("--count", type=int, default=3_000, help="blocks for the C++ core")
    parser.add_argument("--sample", type=int, default=100, help="blocks for the slow methods")
    parser.add_argument("--repeat", type=int, default=3, help="runs per method (median)")
    parser.add_argument("--plot", action="store_true", help=f"only redraw from {RESULTS.name}")
    args = parser.parse_args()
    if not args.plot:
        results = run_all(
            build_stages(), args.blocks_dir, args.start, args.count, args.sample, args.repeat
        )
        DOCS.mkdir(exist_ok=True)
        RESULTS.write_text(json.dumps(results, indent=1) + "\n")
    plot(json.loads(RESULTS.read_text()))


if __name__ == "__main__":
    main()
