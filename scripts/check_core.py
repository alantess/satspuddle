#!/usr/bin/env -S uv run python
"""Check satspuddle.satspuddle_core on real blocks: its tables must equal the Python code's.

C++ reads the blocks from the node's files; Python fetches the same ones over REST (the
node needs ``-rest`` and Core 30 or later) with the usual BTC_RPC_* environment. Heights
are spread evenly over the whole chain, so old and new block formats are both covered.

Typical usage example:

    scripts/check_core.py                # from the repo root
    scripts/check_core.py --count 1000 --blocks-dir /mnt/node/blocks
"""

import argparse
import sys
from pathlib import Path

import anyio
import polars as pl

from satspuddle.block.block import Block
from satspuddle.block.fees import block_fee_stats, spent_values, tx_fees
from satspuddle.satspuddle_core import BlockPipeline
from satspuddle.utils.rpc import AsyncBitcoinRPC, RPCConfig
from satspuddle.utils.storage import DataBuffer, Table

TABLES = (Table.BLOCKS, Table.TX_FEES, Table.BLOCK_FEES)
MIN_DEPTH = 10  # stay below the tip, where the chain can still change


async def python_tables(
    rpc: AsyncBitcoinRPC, buffer: DataBuffer, height: int
) -> dict[str, pl.DataFrame]:
    """One block's tables, as the Python code builds them; leaves the buffer empty."""
    block_hash = await rpc.call("getblockhash", height)
    block = Block.deserialize(await rpc.rest(f"block/{block_hash}.bin"))
    fees = tx_fees(block, spent_values(await rpc.rest(f"spenttxouts/{block_hash}.bin")))
    buffer.put(Table.BLOCKS, [block], height=height)
    buffer.put(Table.TX_FEES, fees, height=height)  # queues nothing if there are no fees
    buffer.put(Table.BLOCK_FEES, [block_fee_stats(height, fees)])
    return dict(buffer.drain())


async def check(blocks_dir: Path, count: int) -> bool:
    """Compare count heights; returns whether all of them match."""
    matching = different = refused = 0
    buffer = DataBuffer()
    async with AsyncBitcoinRPC(RPCConfig.from_env()) as rpc:
        top = await rpc.call("getblockcount") - MIN_DEPTH
        heights = sorted({top * i // max(count - 1, 1) for i in range(count)})
        with BlockPipeline(blocks_dir, heights) as pipeline:
            for batch in pipeline:
                for _, reason in batch.refused:
                    refused += 1
                    print(f"refused: {reason}")
                tables = {table: pl.DataFrame(getattr(batch, table)) for table in TABLES}
                for height in tables[Table.BLOCKS]["height"]:
                    expected = await python_tables(rpc, buffer, height)
                    wrong = [
                        str(table)
                        for table, frame in tables.items()
                        if not (rows := frame.filter(pl.col("height") == height)).equals(
                            expected.get(table, rows.clear())
                        )
                    ]
                    if wrong:
                        different += 1
                        print(f"height {height:,}: {', '.join(wrong)} differ")
                    else:
                        matching += 1
                        if matching % 50 == 0:
                            print(f"{matching} blocks match, at height {height:,}")
    print(f"{matching} of {len(heights)} blocks match; {different} differ, {refused} refused")
    return matching == len(heights)


def main() -> None:
    parser = argparse.ArgumentParser(description="Check the C++ tables against Python's.")
    parser.add_argument("--blocks-dir", type=Path, default=Path.home() / ".bitcoin/blocks")
    parser.add_argument("--count", type=int, default=200, help="how many heights to compare")
    args = parser.parse_args()
    sys.exit(0 if anyio.run(check, args.blocks_dir, args.count) else 1)


if __name__ == "__main__":
    main()
