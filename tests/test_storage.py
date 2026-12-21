"""Tests for the on-disk tables: DataBuffer's queueing and writer, and the read API
(load_table, load_range, load_blocks, stored_heights, compact). No node needed.

Typical usage example:

    uv run pytest tests/test_storage.py
"""

import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from satspuddle.block.block import Block
from satspuddle.block.fees import BlockFeeStats
from satspuddle.mempool.estimates import FeeEstimate, MempoolHealth
from satspuddle.mempool.mempool import MempoolStats
from satspuddle.utils.storage import (
    BufferClosed,
    DataBuffer,
    Table,
    compact,
    load,
    load_blocks,
    load_range,
    load_table,
    stored_heights,
)

BLOCK_170 = Block.deserialize(
    bytes.fromhex((Path(__file__).parent / "data/block_170.hex").read_text())
)


@dataclass(frozen=True)
class Row:
    a: int
    rates: tuple[float, ...] = (0.5, 1.5)
    counts: tuple[int, ...] = (1, 2)


def fee_stats(height: int, total_fee: int = 0, tx_count: int = 1) -> BlockFeeStats:
    return BlockFeeStats(height, tx_count, 0, total_fee, 0, 0, 0, 0, (0, 0, 0, 0, 0))


def write_part(root: Path, table: str, rows: Sequence[Any], **columns: Any) -> None:
    """One part file per call, named after every earlier one."""
    buffer = DataBuffer()
    buffer.put(table, rows, **columns)
    buffer.flush(root)
    time.sleep(0.001)  # distinct time_ns names, in order


def test_put_get_is_fifo_with_keyword_columns_first():
    buffer = DataBuffer()
    buffer.put("t", [], height=1)  # no-op
    buffer.put("t", [{"a": 1}], height=1)
    buffer.put("u", [{"a": 2}])
    table, chunk = buffer.get(timeout=0)
    assert (table, chunk.columns, chunk.row(0)) == ("t", ["height", "a"], (1, 1))
    assert buffer.get(timeout=0)[0] == "u"


def test_put_times_out_when_full_but_lets_one_oversized_chunk_in():
    buffer = DataBuffer(max_bytes=1)
    buffer.put("t", [{"a": 1}])  # larger than max_bytes, but the buffer was empty
    with pytest.raises(TimeoutError):
        buffer.put("t", [{"a": 2}], timeout=0.01)


def test_closed_buffer():
    buffer = DataBuffer()
    with pytest.raises(TimeoutError):
        buffer.get(timeout=0.01)
    buffer.close()
    with pytest.raises(BufferClosed):
        buffer.put("t", [{"a": 1}])
    with pytest.raises(BufferClosed):
        buffer.get()


@pytest.mark.parametrize(
    "rows", [[fee_stats(1)], [{"a": 1}, {"height": 1}]], ids=["field", "2nd-row"]
)
def test_keyword_column_clashing_with_a_row_field_is_rejected(rows):
    with pytest.raises(ValueError, match=r"\['height'\]"):
        DataBuffer().put("t", rows, height=2)


def test_run_writes_one_file_per_table(tmp_path):
    buffer = DataBuffer()
    for height in range(3):
        buffer.put("a", [{"x": height}], height=height)
        buffer.put("b", [{"y": height}, {"y": -height}])
    buffer.close()
    buffer.run(tmp_path)  # closed: writes everything and returns
    assert [len(list((tmp_path / t).iterdir())) for t in "ab"] == [1, 1]
    assert load_table(tmp_path, "a").collect()["height"].to_list() == [0, 1, 2]
    assert load_table(tmp_path, "b").collect().height == 6


def test_flush_writes_one_file_per_table(tmp_path):
    buffer = DataBuffer()
    buffer.put("a", [{"x": 1}])
    buffer.put("b", [{"x": 2}])
    buffer.put("a", [{"x": 3}])
    paths = buffer.flush(tmp_path)
    assert [p.parent.name for p in paths] == ["a", "b"]
    assert load(paths[0])["x"].to_list() == [1, 3]


def test_row_kinds(tmp_path):
    buffer = DataBuffer()
    buffer.put("rows", [Row(1), Row(2, (2.5,), (3,))])  # one dataclass: polars reads it
    buffer.put("rows", [Row(3), {"a": 4, "rates": [4.5], "counts": [5]}])  # mixed: as dicts
    buffer.put("blocks", [BLOCK_170])
    with pytest.raises(TypeError, match="no row converter for int"):
        buffer.put("rows", [1])
    buffer.flush(tmp_path)

    rows = load_table(tmp_path, "rows").collect()
    assert rows.schema["rates"] == pl.List(pl.Float64)
    assert rows.schema["counts"] == pl.List(pl.Int64)
    assert rows.rows() == [
        (1, [0.5, 1.5], [1, 2]), (2, [2.5], [3]), (3, [0.5, 1.5], [1, 2]), (4, [4.5], [5]),
    ]  # fmt: skip
    block = load_table(tmp_path, "blocks").collect().row(0, named=True)
    assert (block["hash"], block["tx_count"], block["weight"]) == (
        BLOCK_170.id(), 2, BLOCK_170.weight(),
    )  # fmt: skip


def test_load_table_without_files(tmp_path):
    with pytest.raises(FileNotFoundError, match="no blocks files under"):
        load_table(tmp_path, Table.BLOCKS)


def test_load_range_is_inclusive_and_newest_wins(tmp_path):
    write_part(tmp_path, Table.BLOCK_FEES, [fee_stats(h, total_fee=1) for h in range(5)])
    write_part(tmp_path, Table.BLOCK_FEES, [fee_stats(2, total_fee=2)])
    write_part(tmp_path, Table.BLOCK_FEES, [fee_stats(3, total_fee=3)])
    frame = load_range(tmp_path, Table.BLOCK_FEES, 1, 3).collect()
    assert frame.select("height", "total_fee").rows() == [(1, 1), (2, 2), (3, 3)]


def test_load_blocks_joins_fees_and_optional_mempool_tables(tmp_path):
    blocks = [{"hash": str(h), "tx_count": 7} for h in range(3)]
    write_part(tmp_path, Table.BLOCKS, blocks[:2], height=1)  # heights 1, 1: newest wins
    write_part(tmp_path, Table.BLOCKS, blocks[2:], height=2)
    write_part(tmp_path, Table.BLOCK_FEES, [fee_stats(1), fee_stats(2), fee_stats(3)])
    frame = load_blocks(tmp_path).collect()
    assert frame.select("height", "hash", "tx_count").rows() == [(1, "1", 7), (2, "2", 7)]
    assert not any(c.startswith("mempool_") or c.endswith("_right") for c in frame.columns)

    stats = MempoolStats(2, 0, 5, 0, 0, (0.0,) * 5, (0,) * 8)
    write_part(tmp_path, Table.MEMPOOL_STATS, [stats])
    frame = load_blocks(tmp_path).collect()
    assert frame["mempool_count"].to_list() == [None, 5]
    assert "mempool_height" not in frame.columns

    write_part(tmp_path, Table.MEMPOOL_HEALTH, [MempoolHealth(1, 8, 4), MempoolHealth(9, 8, 4)])
    frame = load_blocks(tmp_path).collect()
    assert frame["mempool_txs_weight"].to_list() == [4, None]
    assert "block_weight" not in frame.columns  # total_weight has it


def test_stored_heights_needs_every_row_of_a_block(tmp_path):
    assert stored_heights(tmp_path) == set()
    for height in (1, 2, 4):
        write_part(tmp_path, Table.BLOCKS, [{"hash": "x"}], height=height)
    assert stored_heights(tmp_path) == set()
    fees = [fee_stats(2), fee_stats(3), fee_stats(4, tx_count=2)]  # 2: coinbase-only
    write_part(tmp_path, Table.BLOCK_FEES, fees)
    assert stored_heights(tmp_path) == {2}  # 4 lacks its tx_fees rows (a crash)
    write_part(tmp_path, Table.TX_FEES, [{"txid": "t"}], height=4)
    assert stored_heights(tmp_path) == {2, 4}


def test_compact_merges_parts_into_the_newest(tmp_path):
    write_part(tmp_path, Table.BLOCK_FEES, [fee_stats(1, total_fee=1)])
    assert compact(tmp_path, Table.BLOCK_FEES) is None  # a single part
    write_part(tmp_path, Table.BLOCK_FEES, [fee_stats(1, total_fee=2), fee_stats(2)])
    write_part(tmp_path, Table.BLOCK_FEES, [fee_stats(2, total_fee=3)])
    newest = max((tmp_path / Table.BLOCK_FEES).iterdir())

    assert compact(tmp_path, Table.BLOCK_FEES) == newest
    assert list((tmp_path / Table.BLOCK_FEES).iterdir()) == [newest]
    assert load(newest).select("height", "total_fee").sort("height").rows() == [(1, 2), (2, 3)]


def test_compact_keeps_the_estimates_of_every_time_and_target(tmp_path):
    asked = [("block_policy", 2), ("block_policy", 6), ("mempool_policy", 2)]
    estimates = [FeeEstimate(estimator, target, target, 0.1, 0.2) for estimator, target in asked]
    for taken in (1, 2):
        write_part(tmp_path, Table.FEE_ESTIMATES, estimates, height=9, time=taken)
    compact(tmp_path, Table.FEE_ESTIMATES)
    assert load_range(tmp_path, Table.FEE_ESTIMATES, 9, 9).collect().height == 6
