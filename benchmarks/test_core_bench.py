"""Benchmarks for the C++ core: from the node's block files to Polars tables in memory.

Needs the node's block files on this machine; skipped if the C++ module isn't built.

Typical usage example:

    uv run pytest benchmarks/test_core_bench.py
"""

import os
from pathlib import Path

import polars as pl
import pytest

pytest.importorskip("btc.satspuddle_core", reason="build the SatsPuddle Core C++ module first")
from btc.satspuddle_core import Batch, BlockPipeline

BLOCKS_DIR = Path.home() / ".bitcoin/blocks"
HEIGHTS = range(840_000, 841_000)
N_THREADS = min(os.process_cpu_count() or 1, 64)


type Tables = tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]  # blocks, tx_fees, block_fees


def load_batches(threads: int) -> list[Batch]:
    """Find, read and parse the blocks; the tables are still C++ memory."""
    with BlockPipeline(BLOCKS_DIR, HEIGHTS, threads=N_THREADS) as pipeline:
        return list(pipeline)


def to_polars(batches: list[Batch]) -> Tables:
    """Hand the C++ tables to Polars."""
    return (
        pl.concat(pl.DataFrame(batch.blocks) for batch in batches),
        pl.concat(pl.DataFrame(batch.tx_fees) for batch in batches),
        pl.concat(pl.DataFrame(batch.block_fees) for batch in batches),
    )


def check(tables: Tables) -> None:
    """Every requested block is there, and the two fee tables agree."""
    blocks, tx_fees, block_fees = tables
    assert blocks["height"].to_list() == list(HEIGHTS)
    assert tx_fees["fee"].sum() == block_fees["total_fee"].sum()


@pytest.fixture(scope="module")
def batches() -> list[Batch]:
    return load_batches(threads=N_THREADS)


@pytest.mark.parametrize("threads", [1, N_THREADS])
def test_core_end_to_end(benchmark, threads: int):
    """Everything: find the blocks, read and parse them, and build the Polars tables."""
    tables = benchmark.pedantic(
        lambda: to_polars(load_batches(threads)),
        rounds=5,
        warmup_rounds=1,  # loads the files into the OS's cache, so no round waits for the drive
    )
    check(tables)
    # Saved with --benchmark-json.
    benchmark.extra_info["blocks"] = len(HEIGHTS)
    benchmark.extra_info["fee_rows"] = tables[1].height
    benchmark.extra_info["table_bytes"] = sum(table.estimated_size() for table in tables)


def test_core_handover(benchmark, batches: list[Batch]):
    """Only the step from C++ tables to Polars tables."""
    check(benchmark(to_polars, batches))


def test_core_read_from_memory(benchmark, batches: list[Batch]):
    """Add up the fee column of the finished table, every row."""
    _, tx_fees, block_fees = to_polars(batches)
    total = benchmark(lambda: tx_fees["fee"].sum())
    assert total == block_fees["total_fee"].sum()
