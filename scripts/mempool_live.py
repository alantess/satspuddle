#!/usr/bin/env -S uv run python
"""Watch the node's mempool live in the terminal (rich Live tables over ZMQ ``sequence``).

Seeds the mempool over RPC, then follows ZMQ events with MempoolTracker; the tables are
redrawn every --interval seconds, with the node's fee estimates and the mempool's health.
Needs Bitcoin Core 32, ``zmqpubsequence`` in bitcoin.conf and the same BTC_RPC_* / BTC_ZMQ_*
environment as the rest of the project. Ctrl+C to stop.

Typical usage example:

    scripts/mempool_live.py                # from the repo root
    scripts/mempool_live.py --interval 0.5
"""

import argparse
import time
from collections import deque
from datetime import UTC, datetime

import anyio
from rich.columns import Columns
from rich.console import Group
from rich.live import Live
from rich.table import Table
from rich.text import Text

from satspuddle.block.fees import PERCENTILES
from satspuddle.mempool.estimates import (
    MIN_SHARE,
    EstimateUnavailable,
    MempoolHealth,
    fee_estimate,
    mempool_health,
    mempool_share,
)
from satspuddle.mempool.mempool import FEERATE_LEVELS, MempoolStats, mempool_stats
from satspuddle.mempool.tracker import BlockUpdate, MempoolTracker
from satspuddle.utils.rpc import AsyncBitcoinRPC, RPCConfig
from satspuddle.utils.zmq_client import Topic, ZMQConfig, ZMQSubscriber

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
    for level, vsize in sorted(zip(FEERATE_LEVELS, stats.vsize_above, strict=True)):
        table.add_row(f"≥ {level:g}", f"{vsize / 1e6:,.2f}", f"{vsize / BLOCK_VSIZE:,.1f}")
    return table


async def estimates(rpc: AsyncBitcoinRPC, height: int) -> Table:
    table = Table(title="Node's fee estimates for the next 2 blocks", title_justify="left")
    table.add_column("sat/vB", style="bold cyan")
    table.add_column("economical", justify="right")
    table.add_column("conservative", justify="right")
    asked = f"asked at {datetime.now(UTC):%H:%M:%S} UTC, next block {height:,}"
    table.caption = Text(asked, style="table.caption")
    for estimator in ("block_policy", "mempool_policy"):
        try:
            answer = await fee_estimate(rpc, estimator)
        except EstimateUnavailable as e:
            table.add_row(estimator, "-", "-")
            table.caption.append(f"\n{e}", style="red")
        else:
            table.add_row(estimator, f"{answer.economical:.3f}", f"{answer.conservative:.3f}")
    return table


def health_table(health: list[MempoolHealth]) -> Table:
    table = Table(title="Mempool health", title_justify="left", show_footer=True)
    share = mempool_share(health)
    color = "green" if share >= MIN_SHARE else "red"
    table.add_column("mined block", "all", justify="right", style="bold cyan")
    table.add_column("was in the mempool", Text(f"{share:.1%}", style=color), justify="right")
    for block in health:
        table.add_row(f"{block.height:,}", f"{mempool_share([block]):.1%}")
    table.caption = f"mempool_policy needs {MIN_SHARE:.0%}"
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
                ours = Group(
                    summary(stats, change, tracker.height, sub.dropped.total()), fee_bands(stats)
                )
                node = Group(
                    await estimates(rpc, tracker.height + 1),
                    health_table(await mempool_health(rpc)),
                )
                live.update(Group(Columns([ours, node]), recent_blocks(blocks)), refresh=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Watch the node's mempool live.")
    parser.add_argument("--interval", type=float, default=1.0, help="seconds between redraws")
    try:
        anyio.run(main, parser.parse_args().interval)
    except KeyboardInterrupt:
        pass
