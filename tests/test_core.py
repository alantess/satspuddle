"""Tests for btc.satspuddle_core: its tables must equal the ones the Python code builds.

They run on small fake block files (blockfiles.py), so no node is needed. Build the module
first, from core/; without it these tests are skipped:

    uv run conan build . -pr:a ./conan.profile --build=missing

Typical usage example:

    uv run pytest tests/test_core.py
"""

from collections.abc import Iterable, Sequence
from pathlib import Path
from random import Random

import polars as pl
import pytest
from blockfiles import (
    NO_XOR,
    FakeBlock,
    block_record,
    make_block,
    make_chain,
    undo_record,
    write_file,
)
from polars.testing import assert_frame_equal

from btc.block.fees import block_fee_stats, tx_fees
from btc.utils.storage import DataBuffer, Table

core = pytest.importorskip("btc.satspuddle_core", reason="build core/ first")

TABLES = (Table.BLOCKS, Table.TX_FEES, Table.BLOCK_FEES)
XOR_KEY = bytes.fromhex("0123456789abcdef")


@pytest.fixture(scope="module")
def chain() -> list[FakeBlock]:
    return make_chain(Random(1), 40)


def write_folder(folder: Path, chain: Sequence[FakeBlock], key: bytes = NO_XOR) -> None:
    """Two files of blocks in shuffled order, with their undo data in height order."""
    (folder / "xor.dat").write_bytes(key)
    middle = len(chain) // 2
    for number, part in enumerate((chain[:middle], chain[middle:])):
        blocks = [block_record(fake) for fake in part]
        first = blocks[:1]  # genesis always comes first
        rest = blocks[1:]
        Random(number).shuffle(rest)
        undo = [undo_record(fake) for fake in part if fake is not chain[0]]
        write_file(folder / f"blk{number:05d}.dat", first + rest, key)
        write_file(folder / f"rev{number:05d}.dat", undo, key)


def write_one_file(
    folder: Path, blocks: Iterable[bytes], undo: Iterable[bytes], number: int = 0
) -> None:
    write_file(folder / f"blk{number:05d}.dat", blocks)
    write_file(folder / f"rev{number:05d}.dat", undo)


def python_tables(chain: Sequence[FakeBlock], heights: Iterable[int]) -> dict[str, pl.DataFrame]:
    """The tables as the Python code builds them."""
    buffer = DataBuffer()
    for height in heights:
        fake = chain[height]
        fees = tx_fees(fake.block, fake.input_values)
        buffer.put(Table.BLOCKS, [fake.block], height=height)
        buffer.put(Table.TX_FEES, fees, height=height)
        buffer.put(Table.BLOCK_FEES, [block_fee_stats(height, fees)])
    chunks = buffer.drain()
    return {table: pl.concat(f for name, f in chunks if name == table) for table in TABLES}


def load(folder: Path, heights: Iterable[int]) -> tuple[dict[str, pl.DataFrame], dict[int, str]]:
    """The tables from C++, and the refused heights with their reasons."""
    with core.BlockPipeline(folder, list(heights), threads=4, min_depth=0) as pipeline:
        batches = list(pipeline)
    tables = {
        table: pl.concat(pl.DataFrame(getattr(batch, table)) for batch in batches)
        for table in TABLES
    }
    return tables, dict(pair for batch in batches for pair in batch.refused)


def assert_same_tables(got: dict[str, pl.DataFrame], expected: dict[str, pl.DataFrame]) -> None:
    for table in TABLES:
        assert_frame_equal(got[table], expected[table])  # names, types, order and values


def test_tables_match_python(tmp_path, chain):
    write_folder(tmp_path, chain, XOR_KEY)
    heights = [height for height in range(len(chain)) if height % 7 != 3]  # with gaps
    got, refused = load(tmp_path, heights)
    assert refused == {}
    assert_same_tables(got, python_tables(chain, heights))


def test_junk_between_records_is_skipped(tmp_path, chain):
    junk = [bytes(500), b"\xf9\xbe\xb4\xd9" + bytes(90), block_record(chain[3])[50:]]
    blocks = [block_record(fake) for fake in chain]
    undo = [undo_record(fake) for fake in chain[1:]]
    blocks[5:5] = junk
    undo[5:5] = junk
    write_one_file(tmp_path, [*blocks, bytes(3000)], [*undo, bytes(3000)])  # Core pads the end
    got, refused = load(tmp_path, range(len(chain)))
    assert refused == {}
    assert_same_tables(got, python_tables(chain, range(len(chain))))


def test_undo_record_out_of_order_is_found(tmp_path, chain):
    undo = [undo_record(fake) for fake in chain[1:]]
    undo.append(undo.pop(2))
    write_one_file(tmp_path, map(block_record, chain), undo)
    got, refused = load(tmp_path, range(len(chain)))
    assert refused == {}
    assert_same_tables(got, python_tables(chain, range(len(chain))))


def test_twin_is_refused(tmp_path):
    """A stale block with the same parent and tx count could swap undo data with the real one."""
    rng = Random(2)
    chain = make_chain(rng, 3)
    chain.append(make_block(rng, chain[-1].hash, 4))
    twin = make_block(rng, chain[2].hash, 4)
    chain.append(make_block(rng, chain[-1].hash, 2))  # makes chain[3] the winner
    blocks = [chain[0], twin, *chain[1:]]
    undo = [*chain[1:3], twin, *chain[3:]]
    write_one_file(tmp_path, map(block_record, blocks), map(undo_record, undo))
    got, refused = load(tmp_path, range(5))
    assert list(refused) == [3]
    assert "stale block" in refused[3]
    assert_same_tables(got, python_tables(chain, [0, 1, 2, 4]))


def test_bad_blocks_are_refused_and_the_rest_load(tmp_path, chain):
    with_fees = [height for height, fake in enumerate(chain) if fake.block.tx_count > 1]
    damaged, unvalidated = with_fees[2], with_fees[-1]
    blocks = [bytearray(block_record(fake)) for fake in chain]
    blocks[damaged][-1] ^= 1  # the last transaction's locktime
    undo = [undo_record(fake) for fake in chain[1:] if fake is not chain[unvalidated]]
    write_one_file(tmp_path, blocks, undo)
    got, refused = load(tmp_path, range(len(chain)))
    assert sorted(refused) == [damaged, unvalidated]
    assert "Merkle root" in refused[damaged]
    assert "undo data" in refused[unvalidated]
    good = [height for height in range(len(chain)) if height not in refused]
    assert_same_tables(got, python_tables(chain, good))


def test_damaged_bytes_raise_value_error(chain):
    fake = max(chain, key=lambda fake: fake.block.tx_count)
    raw = fake.block.serialize()
    assert len(core._block_batch(raw, fake.undo, 1).blocks) == 1
    for size in range(len(raw)):
        with pytest.raises(ValueError):
            core._block_batch(raw[:size], fake.undo, 1)
    for size in range(len(fake.undo)):
        with pytest.raises(ValueError):
            core._block_batch(raw, fake.undo[:size], 1)


@pytest.mark.parametrize(
    ("heights", "options", "message"),
    [
        ([1], {"threads": 0}, "threads must be 1 to 64"),
        ([1], {"threads": 65}, "threads must be 1 to 64"),
        ([1], {"min_depth": -1}, "min_depth must be 0 or more"),
        ([2, 1], {}, "heights must be increasing"),
        ([1, 1], {}, "heights must be increasing"),
        ([-1], {}, "height -1 is not usable"),
        ([34], {}, "highest usable height is 33"),  # the tip is 39, min_depth 6
    ],
)
def test_bad_arguments(tmp_path, chain, heights, options, message):
    write_folder(tmp_path, chain)
    with pytest.raises(ValueError, match=message):
        core.BlockPipeline(tmp_path, heights, **options)


def test_wrong_folder(tmp_path, chain):
    with pytest.raises(ValueError, match="no blk00000.dat"):
        core.BlockPipeline(tmp_path, [1])
    write_folder(tmp_path, chain, XOR_KEY)
    (tmp_path / "xor.dat").write_bytes(NO_XOR)
    with pytest.raises(ValueError, match="xor.dat does not match"):
        core.BlockPipeline(tmp_path, [1])


def test_unreadable_file_is_an_os_error(tmp_path, chain):
    write_folder(tmp_path, chain)
    (tmp_path / "blk00001.dat").unlink()
    (tmp_path / "blk00001.dat").mkdir()
    with pytest.raises(OSError, match="blk00001.dat"):
        core.BlockPipeline(tmp_path, [1])


def test_close_ends_the_iteration(tmp_path, chain):
    write_folder(tmp_path, chain)
    pipeline = core.BlockPipeline(tmp_path, [1, 2])
    pipeline.close()
    pipeline.close()
    assert list(pipeline) == []


def test_tables_outlive_the_pipeline(tmp_path, chain):
    write_folder(tmp_path, chain)
    pipeline = core.BlockPipeline(tmp_path, list(range(30)))
    batch = next(pipeline)
    frame = pl.DataFrame(batch.tx_fees)
    del pipeline, batch
    assert_frame_equal(frame, python_tables(chain, range(30))[Table.TX_FEES])


@pytest.fixture(scope="module")
def twice(chain) -> int:
    """The height of a block with fees, which the tests below store in two files."""
    return next(height for height in range(5, len(chain)) if chain[height].block.tx_count > 1)


def test_undo_data_next_to_the_second_copy(tmp_path, chain, twice):
    """A node that stopped without saving its index stores a block again, with its undo data."""
    first, second = chain[:twice], chain[twice:]
    blocks = [*map(block_record, first), block_record(chain[twice])]
    write_one_file(tmp_path, blocks, map(undo_record, first[1:]))
    write_one_file(tmp_path, map(block_record, second), map(undo_record, second), number=1)
    got, refused = load(tmp_path, range(len(chain)))
    assert refused == {}
    assert_same_tables(got, python_tables(chain, range(len(chain))))


def test_damaged_copy_is_passed_over(tmp_path, chain, twice):
    """The first copy is damaged; its undo data, next to it, still goes with the second copy."""
    damaged = bytearray(block_record(chain[twice]))
    damaged[-1] ^= 1  # the last transaction's locktime
    first, second = chain[:twice], chain[twice:]
    blocks = [*map(block_record, first), bytes(damaged)]
    write_one_file(tmp_path, blocks, map(undo_record, chain[1 : twice + 1]))
    write_one_file(tmp_path, map(block_record, second), map(undo_record, second[1:]), number=1)
    got, refused = load(tmp_path, range(len(chain)))
    assert refused == {}
    assert_same_tables(got, python_tables(chain, range(len(chain))))


def test_twin_next_to_the_second_copy_is_refused(tmp_path):
    """The twin's undo data is in the second copy's undo file, which is searched too."""
    rng = Random(3)
    chain = make_chain(rng, 3)
    chain.append(make_block(rng, chain[-1].hash, 4))
    twin = make_block(rng, chain[2].hash, 4)
    chain.append(make_block(rng, chain[-1].hash, 2))  # makes chain[3] the winner
    write_one_file(tmp_path, map(block_record, chain), map(undo_record, [*chain[1:3], chain[4]]))
    stored_again = [chain[3], twin]
    write_one_file(
        tmp_path, map(block_record, stored_again), map(undo_record, stored_again), number=1
    )
    got, refused = load(tmp_path, range(5))
    assert list(refused) == [3]
    assert "stale block" in refused[3]
    assert_same_tables(got, python_tables(chain, [0, 1, 2, 4]))
