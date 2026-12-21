"""Examples: transactions, scripts and blocks from the node, over ZMQ, RPC and its block files.

ZMQ pushes new transactions and blocks as they happen; RPC looks up any past one. Both
read the node's settings from the BTC_RPC_* / BTC_ZMQ_* env vars. The C++ core reads the
block files themselves, so it needs neither, but the node must be on this machine.

    ZMQ (live):
      mempool       parse new mempool transactions and name their output scripts
      blocks        decode the header of each new block (one every ~10 minutes)
    RPC (lookup):
      tx TXID       a transaction's fee, the outputs it spends and its output scripts
      block HEIGHT  a block's header, checked against the node's hash
    C++ core (block files):
      core          asks for a block range, loads it, shows the speeds, then lets you
                    look up its blocks and transactions

Typical usage example:

    uv run python examples/examples.py mempool --count 5
    uv run python examples/examples.py tx 452c629d67e41baec3ac6f04fe744b4b9617f8f859c63b3002f8684e7a4fee03
    uv run python examples/examples.py block 170
    uv run python examples/examples.py core
"""

import argparse
import os
import resource
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import anyio
import polars as pl
import psutil
from rich.progress import BarColumn, MofNCompleteColumn, Progress, TextColumn, TimeElapsedColumn
from rich.table import Table as TextTable

from satspuddle.block.block import BlockHeader
from satspuddle.block.constants import HEADER_SIZE
from satspuddle.script.script import Script
from satspuddle.tx.fetch import get_parsed_transaction, prev_outputs
from satspuddle.tx.parser import parse_transaction
from satspuddle.tx.transaction import Transaction, TxOut
from satspuddle.utils.log import console
from satspuddle.utils.rpc import AsyncBitcoinRPC, RPCConfig
from satspuddle.utils.storage import Table
from satspuddle.utils.zmq_client import Topic, ZMQConfig, ZMQSubscriber

CORE_TABLES = (Table.BLOCKS, Table.TX_FEES, Table.BLOCK_FEES)
MIN_FREE = 4 * 2**30  # core stops loading when the machine has less memory than this left
TOP_TXS = 10  # listed for each block
MB = 1e6


def script_type(script: Script) -> str:
    """A short name for a script_pubkey's template."""
    if script.is_p2pkh:
        return "p2pkh"
    if script.is_p2sh:
        return "p2sh"
    if script.is_unspendable:
        return "op_return"
    match script.witness_program:
        case (0, program) if len(program) == 20:
            return "p2wpkh"
        case (0, program) if len(program) == 32:
            return "p2wsh"
        case (1, program) if len(program) == 32:
            return "p2tr"
        case (version, _):
            return f"witness_v{version}"
    return "other"


def print_inputs(tx: Transaction, spent: list[TxOut]) -> None:
    """Print what each input spends: the amount and the spent output's script type."""
    for i, (tx_in, prev_output) in enumerate(zip(tx.inputs, spent, strict=True)):
        kind = script_type(prev_output.script_pubkey)
        print(
            f"  input {i}: {prev_output.value:>12} sat  {kind:10} {'witness' if tx_in.witness else ''}"
        )


# --- ZMQ: live -----------------------------------------------------------------------


async def watch_mempool(count: int) -> None:
    """Print each new mempool transaction: its size, inputs and output script types."""
    async with ZMQSubscriber(ZMQConfig.from_env(), [Topic.RAWTX]) as sub:
        for _ in range(count):
            tx = parse_transaction((await sub.recv()).body.hex())
            outputs = ", ".join(f"{o.value} sat {script_type(o.script_pubkey)}" for o in tx.outputs)
            print(f"{tx.id()}  {tx.vsize()} vB  {tx.tx_in_count} in  ->  {outputs}")


async def watch_blocks(count: int) -> None:
    """Print the header of each new block: its hash, parent, time and target bits."""
    async with ZMQSubscriber(ZMQConfig.from_env(), [Topic.RAWBLOCK]) as sub:
        for _ in range(count):
            block = (await sub.recv()).body
            print(BlockHeader.deserialize(block[:HEADER_SIZE]), f"({len(block):,} bytes)")


# --- RPC: lookup ---------------------------------------------------------------------


async def show_transaction(txid: str) -> None:
    """Print a transaction's fee, the outputs it spends and its output scripts."""
    tx = await get_parsed_transaction(txid)
    spent = await prev_outputs(tx)
    fee = tx.fee([prev_output.value for prev_output in spent])
    print(f"{tx.id()}  {tx.vsize()} vB  fee {fee} sat ({fee / tx.vsize():.1f} sat/vB)")
    for i, tx_out in enumerate(tx.outputs):
        print(f"  output {i}: {tx_out.value:>11} sat  {tx_out.script_pubkey.to_asm()}")
    print_inputs(tx, spent)


async def show_block(height: int) -> None:
    """Print the header of the block at height, checking our hash against the node's."""
    async with AsyncBitcoinRPC(RPCConfig.from_env()) as rpc:
        block_hash = await rpc.call("getblockhash", height)
        raw = bytes.fromhex(await rpc.call("getblockheader", block_hash, False))  # False: hex
    header = BlockHeader.deserialize(raw)
    print(header)
    print("hash matches the node" if header.id() == block_hash else "HASH MISMATCH")


# --- C++ core: block files --------------------------------------------------------------


@dataclass
class Loaded:
    """A block range in memory, and what loading it took.

    Attributes:
        tables: The blocks, tx_fees and block_fees tables.
        refused: Heights that could not be loaded, each with the reason.
        index_seconds: Finding the blocks in the files.
        seconds: Reading and parsing them.
        cpu_seconds: CPU time used meanwhile, summed over all threads.
    """

    tables: dict[Table, pl.DataFrame]
    refused: list[tuple[int, str]]
    index_seconds: float
    seconds: float
    cpu_seconds: float


def ask[T](question: str, default: T, convert: Callable[[str], T]) -> T:
    """Ask until convert accepts the answer; Enter takes the default."""
    while True:
        answer = input(f"{question} [{default}]: ").strip()
        if not answer:
            return default
        try:
            return convert(answer)
        except ValueError as error:
            print(f"  {error}")


def blocks_folder(answer: str) -> Path:
    folder = Path(answer).expanduser()
    if not (folder / "blk00000.dat").is_file():
        raise ValueError(f"no blk00000.dat in {folder}")
    return folder


def whole_number(low: int, high: int | None = None) -> Callable[[str], int]:
    """A converter for ask: a number from low to high."""

    def convert(answer: str) -> int:
        try:
            number = int(answer.replace(",", "").replace("_", ""))
        except ValueError:
            raise ValueError("enter a whole number") from None
        if number < low or (high is not None and number > high):
            raise ValueError(f"enter {low:,} or more" if high is None else f"enter {low} to {high}")
        return number

    return convert


def cpu_time() -> float:
    times = psutil.Process().cpu_times()
    return times.user + times.system


def load_core(blocks_dir: Path, heights: range, threads: int) -> Loaded:
    """Load a block range with the C++ core, with a progress bar."""
    from satspuddle.satspuddle_core import BlockPipeline  # here: the other examples work without it

    parts: dict[Table, list[pl.DataFrame]] = {table: [] for table in CORE_TABLES}
    refused: list[tuple[int, str]] = []
    progress = Progress(
        TextColumn("reading and parsing"),
        BarColumn(),
        MofNCompleteColumn(),
        TextColumn("blocks  {task.fields[rate]:,.0f}/s"),
        TimeElapsedColumn(),
        console=console,
    )
    start = time.perf_counter()
    with console.status("finding the blocks in the files"):
        pipeline = BlockPipeline(blocks_dir, heights, threads=threads)
    index_seconds = time.perf_counter() - start

    start, cpu_start = time.perf_counter(), cpu_time()
    with pipeline, progress:
        task = progress.add_task("", total=len(heights), rate=0.0)
        done = 0
        for batch in pipeline:
            for table in CORE_TABLES:
                parts[table].append(pl.DataFrame(getattr(batch, table)))
            refused += batch.refused
            done += len(batch.blocks) + len(batch.refused)
            progress.update(task, completed=done, rate=done / (time.perf_counter() - start))
            if done < len(heights) and psutil.virtual_memory().available < MIN_FREE:
                print(f"stopped after {done:,} blocks: the machine is almost out of memory")
                break
    seconds, cpu_seconds = time.perf_counter() - start, cpu_time() - cpu_start
    tables = {table: pl.concat(frames) for table, frames in parts.items()}
    return Loaded(tables, refused, index_seconds, seconds, cpu_seconds)


def save_tables(tables: dict[Table, pl.DataFrame], root: Path) -> tuple[int, float]:
    """Write one file per table, as satspuddle.utils.storage lays them out; returns bytes and seconds."""
    size = 0
    start = time.perf_counter()
    for table, frame in tables.items():
        folder = root / table
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{time.time_ns()}-core.arrow"
        partial = path.with_suffix(".tmp")  # readers never see half a file
        with partial.open("wb") as file:
            frame.write_ipc(file)
            file.flush()
            os.fsync(file.fileno())  # wait until the drive has it
        partial.replace(path)
        size += path.stat().st_size
    return size, time.perf_counter() - start


def show_speeds(loaded: Loaded, threads: int, written: int, write_seconds: float) -> None:
    blocks = loaded.tables[Table.BLOCKS]
    raw = blocks["size"].sum()
    cores = loaded.cpu_seconds / loaded.seconds
    in_tables = sum(frame.estimated_size() for frame in loaded.tables.values())
    now = psutil.Process().memory_info().rss
    peak = max(now, resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024)  # Linux: KiB
    of_machine = now / psutil.virtual_memory().total

    table = TextTable(title="How it went", title_justify="left", show_header=False)
    table.add_column(style="bold cyan", no_wrap=True)
    table.add_column(justify="right", style="bold", no_wrap=True)
    table.add_column()
    table.add_row("find blocks", f"{loaded.index_seconds:.2f} s", "once per run")
    table.add_row(
        "read + parse",
        f"{raw / MB / loaded.seconds:,.0f} MB/s",
        f"{raw / MB:,.0f} MB in {loaded.seconds:.2f} s",
    )
    table.add_row(
        "", f"{blocks.height / loaded.seconds:,.0f} blocks/s", f"{blocks.height:,} blocks"
    )
    table.add_row(
        "write to drive",
        f"{written / MB / write_seconds:,.0f} MB/s",
        f"{written / MB:,.0f} MB in {write_seconds:.2f} s",
    )
    table.add_row(
        "CPU while loading",
        f"{cores:.1f} cores",
        f"{threads} threads, {cores / (os.cpu_count() or 1):.0%} of the machine",
    )
    table.add_row("memory now", f"{now / MB:,.0f} MB", f"{of_machine:.1%} of the machine")
    table.add_row("memory peak", f"{peak / MB:,.0f} MB", f"the tables are {in_tables / MB:,.0f} MB")
    console.print(table)


def show_core_block(tables: dict[Table, pl.DataFrame], height: int) -> pl.DataFrame:
    """Print a loaded block; returns its transactions, highest fee rate first."""
    block = tables[Table.BLOCKS].row(by_predicate=pl.col("height") == height, named=True)
    fees = tables[Table.BLOCK_FEES].row(by_predicate=pl.col("height") == height, named=True)
    txs = (
        tables[Table.TX_FEES]
        .filter(pl.col("height") == height)
        .with_columns(feerate=pl.col("fee") * 4 / pl.col("weight"))
        .sort("feerate", descending=True, maintain_order=True)
    )
    print(f"\nblock {height:,}  {block['hash']}")
    print(f"  mined         {datetime.fromtimestamp(block['time'], UTC):%Y-%m-%d %H:%M} UTC")
    print(f"  transactions  {block['tx_count']:,}")
    print(f"  size          {block['size']:,} bytes, weight {block['weight']:,}")
    print(f"  reward        {fees['subsidy']:,} sat new + {fees['total_fee']:,} sat fees")
    if txs.is_empty():
        print("  only the coinbase, so no fees")
        return txs
    percentiles = " / ".join(str(rate) for rate in fees["feerate_percentiles"])
    print(f"  fee rates     {percentiles} sat/vB (10/25/50/75/90% of the weight)")

    table = TextTable(title="Highest fee rates", title_justify="left")
    for name in ("#", "sat/vB", "fee (sat)", "weight"):
        table.add_column(name, justify="right", no_wrap=True)
    table.add_column("txid", overflow="ellipsis")  # cut on a narrow terminal
    for number, tx in enumerate(txs.head(TOP_TXS).iter_rows(named=True), 1):
        row = (str(number), f"{tx['feerate']:,.1f}", f"{tx['fee']:,}", f"{tx['weight']:,}")
        table.add_row(*row, tx["txid"])
    console.print(table)
    return txs


def show_core_tx(txs: pl.DataFrame, number: int) -> None:
    """Print one transaction of show_core_block's list, counting from 1."""
    tx = txs.row(number - 1, named=True)
    print(f"\ntransaction {tx['txid']}")
    print(f"  block     {tx['height']:,}")
    print(f"  fee       {tx['fee']:,} sat")
    print(f"  weight    {tx['weight']:,} ({tx['weight'] / 4:,.2f} vB)")
    print(f"  fee rate  {tx['feerate']:,.1f} sat/vB, number {number:,} of {txs.height:,}")
    print(f"  inputs and outputs: uv run python examples/examples.py tx {tx['txid']}")


def find_tx(txs: pl.DataFrame, txid: str) -> tuple[int, int] | None:
    """A transaction's height and row in the table, or None."""
    found = txs.with_row_index("row").filter(pl.col("txid") == txid.lower())
    return (found["height"][0], found["row"][0]) if found.height else None


def explore(tables: dict[Table, pl.DataFrame]) -> None:
    """Look up blocks and transactions in the loaded tables until the user presses Enter."""
    heights = tables[Table.BLOCKS]["height"]
    while answer := input("\nBlock height or txid (Enter to quit): ").strip():
        txid = None
        if len(answer) == 64:
            if (found := find_tx(tables[Table.TX_FEES], answer)) is None:
                print("  not in these blocks (coinbase transactions aren't listed)")
                continue
            height, txid = found[0], answer
        else:
            try:
                height = whole_number(0)(answer)
            except ValueError as error:
                print(f"  {error}")
                continue
            if height not in heights:
                print(f"  not loaded: choose from {heights.min():,} to {heights.max():,}")
                continue
        txs = show_core_block(tables, height)
        if txid is not None and (found := find_tx(txs, txid)) is not None:
            show_core_tx(txs, found[1] + 1)
        while not txs.is_empty() and (
            answer := input(f"\nTransaction, 1 to {txs.height:,} or a txid (Enter to go back): ")
        ):
            answer = answer.strip()
            if len(answer) == 64:
                if (found := find_tx(txs, answer)) is None:
                    print("  not in this block")
                else:
                    show_core_tx(txs, found[1] + 1)
                continue
            try:
                show_core_tx(txs, whole_number(1, txs.height)(answer))
            except ValueError as error:
                print(f"  {error}")


def run_core() -> None:
    """Ask what to load, load it with the C++ core, show the speeds, then look around."""
    print("Read blocks with the C++ core. Press Enter to take a [default].\n")
    blocks_dir = ask("Folder with the block files", Path.home() / ".bitcoin/blocks", blocks_folder)
    threads = ask("Threads", min(os.cpu_count() or 1, 16), whole_number(1, 64))
    while True:
        first = ask("First block", 840_000, whole_number(0))
        last = ask("Last block", first + 999, whole_number(first))
        try:
            loaded = load_core(blocks_dir, range(first, last + 1), threads)
            break
        except ValueError as error:  # past the tip, or not a usable folder
            print(f"  {error}\n")
    if loaded.tables[Table.BLOCKS].is_empty():
        print(
            "no block could be loaded:", *(reason for _, reason in loaded.refused[:5]), sep="\n  "
        )
        return

    console.bell()
    print(f"Done: {loaded.tables[Table.BLOCKS].height:,} blocks are in memory.")
    for _, reason in loaded.refused[:5]:
        print(f"  not loaded: {reason}")
    if len(loaded.refused) > 5:
        print(f"  and {len(loaded.refused) - 5:,} more")

    if root := input("\nSave the tables in this folder [don't keep them]: ").strip():
        written, write_seconds = save_tables(loaded.tables, Path(root).expanduser())
        print(f"Saved. Read them with satspuddle.utils.storage.load_blocks({root!r}).")
    else:  # still write them once, to measure the drive
        scratch = Path(__file__).parent / "data"  # gitignored; /tmp may be in memory
        scratch.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=scratch) as folder:
            written, write_seconds = save_tables(loaded.tables, Path(folder))
    show_speeds(loaded, threads, written, write_seconds)
    explore(loaded.tables)


def main() -> None:
    parser = argparse.ArgumentParser(description="Transactions, scripts and blocks, live.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, about in (
        ("mempool", "ZMQ: new mempool transactions"),
        ("blocks", "ZMQ: new block headers"),
    ):
        command = commands.add_parser(name, help=about)
        command.add_argument("--count", type=int, default=5, help="messages to handle")
    commands.add_parser("tx", help="RPC: one transaction").add_argument("txid")
    commands.add_parser("block", help="RPC: one block header").add_argument("height", type=int)
    commands.add_parser("core", help="C++: load a block range and look around in it")

    args = parser.parse_args()
    match args.command:
        case "mempool":
            anyio.run(watch_mempool, args.count)
        case "blocks":
            anyio.run(watch_blocks, args.count)
        case "tx":
            anyio.run(show_transaction, args.txid)
        case "block":
            anyio.run(show_block, args.height)
        case "core":
            try:
                run_core()
            except EOFError, KeyboardInterrupt:  # Ctrl+D, Ctrl+C
                print("\nstopped")


if __name__ == "__main__":
    main()
