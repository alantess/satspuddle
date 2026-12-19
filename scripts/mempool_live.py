#!/usr/bin/env -S uv run python
"""Watch the node's mempool live in the terminal (rich Live tables over ZMQ ``sequence``).

Seeds the mempool over RPC, then follows ZMQ events with MempoolTracker; the tables are
redrawn every --interval seconds. Needs ``zmqpubsequence`` in bitcoin.conf and the same
BTC_RPC_* / BTC_ZMQ_* environment as the rest of the project. Ctrl+C to stop.

Typical usage example:

    scripts/mempool_live.py                # from the repo root
    scripts/mempool_live.py --interval 0.5
"""

import argparse
import time
from collections import deque

import anyio
from rich.console import Group
from rich.live import Live
from rich.table import Table
from rich.text import Text

from btc.block.fees import PERCENTILES
from btc.mempool.mempool import FEERATE_LEVELS, MempoolStats, mempool_stats
from btc.mempool.tracker import BlockUpdate, MempoolTracker
from btc.utils.rpc import AsyncBitcoinRPC, RPCConfig
from btc.utils.zmq_client import Topic, ZMQConfig, ZMQSubscriber

BLOCK_VSIZE = 1_000_000  # a full block, in vbytes: vsize / BLOCK_VSIZE = blocks to clear


def summary(stats: MempoolStats, change: int, height: int, dropped: int) -> Table:
    table = Table(title=f"Mempool at height {height:,}", title_justify="left", show_header=False)
    table.add_column(style="bold cyan")
    table.add_column(justify="right")
    table.add_row("transactions", f"{stats.count:,} ({change:+,} since last draw)")
    table.add_row("size", f"{stats.total_vsize / 1e6:,.2f} MvB")
    table.add_row("fees", f"{stats.total_fee / 1e8:,.4f} BTC")
    rates = " / ".join(f"{rate:.2f}" for rate in stats.feerate_percentiles)
    points = "/".join(str(100 * num // den) for num, den in PERCENTILES)
    table.add_row(f"fee rate p{points}", f"{rates} sat/vB")
    table.add_row("ZMQ dropped", Text(str(dropped), style="red" if dropped else "green"))
    return table


def fee_bands(stats: MempoolStats) -> Table:
    table = Table(title="Waiting at or above each fee rate", title_justify="left")
    table.add_column("sat/vB", justify="right", style="bold cyan")
    table.add_column("vsize (MvB)", justify="right")
    table.add_column("blocks to clear", justify="right")
    for level, vsize in zip(FEERATE_LEVELS, stats.vsize_above, strict=True):
        table.add_row(f"≥ {level:g}", f"{vsize / 1e6:,.2f}", f"{vsize / BLOCK_VSIZE:,.1f}")
    return table


def recent_blocks(updates: deque[BlockUpdate]) -> Table:
    table = Table(title="Recent blocks (since start)", title_justify="left")
    for name in ("height", "txs", "mined from ours", "removed", "median fee before"):
        table.add_column(name, justify="right")
    for update in updates:
        mined = sum(left.mined for left in update.exits)
        median = f"{update.stats.feerate_percentiles[2]:.2f} sat/vB" if update.stats else "-"
        table.add_row(
            f"{update.height:,}",
            f"{len(update.block.transactions) - 1:,}",
            f"{mined:,}",
            f"{len(update.exits) - mined:,}",
            median,
        )
    return table


async def main(interval: float) -> None:
    async with (
        AsyncBitcoinRPC(RPCConfig.from_env()) as rpc,
        ZMQSubscriber(ZMQConfig.from_env(), [Topic.SEQUENCE]) as sub,
        anyio.create_task_group() as tg,
    ):
        tracker = MempoolTracker(rpc)
        blocks: deque[BlockUpdate] = deque(maxlen=6)

        async def follow() -> None:
            async for update in tracker.updates(sub):
                blocks.appendleft(update)

        tg.start_soon(follow)
        last_count = None
        with Live(
            Text("waiting for the first ZMQ message, then seeding…"), auto_refresh=False
        ) as live:
            while True:
                await anyio.sleep(interval)
                if tracker.height < 0:  # not seeded yet
                    continue
                stats = mempool_stats(
                    tracker.height + 1, int(time.time()), tracker.entries.values()
                )
                change = stats.count - (last_count if last_count is not None else stats.count)
                last_count = stats.count
                live.update(
                    Group(
                        summary(stats, change, tracker.height, sub.dropped.total()),
                        fee_bands(stats),
                        recent_blocks(blocks),
                    ),
                    refresh=True,
                )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Watch the node's mempool live.")
    parser.add_argument("--interval", type=float, default=1.0, help="seconds between redraws")
    try:
        anyio.run(main, parser.parse_args().interval)
    except KeyboardInterrupt:
        pass
