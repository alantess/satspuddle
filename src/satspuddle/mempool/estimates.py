"""The node's own fee rate estimates, and the health of the mempool behind them.

Bitcoin Core 32 has two estimators, both asked through ``estimatesmartfee``:
    block_policy    how long past transactions took to confirm; an answer per target
    mempool_policy  the block the node would mine right now; one answer, for 2 blocks

mempool_policy needs a healthy mempool: of everything mined in the last 6 blocks, at least
75% (by weight) must have been in the mempool first. Otherwise, or on an older node,
``fee_estimate`` raises ``EstimateUnavailable``; it never falls back to block_policy.

Typical usage example:

    estimate = await fee_estimate(rpc, "mempool_policy")
    estimate.economical, estimate.conservative  # sat/vB
    await fee_estimate(rpc, "block_policy", target=6)
    mempool_share(await mempool_health(rpc))  # 0.81: healthy
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from satspuddle.utils.helpers import btc_to_sats
from satspuddle.utils.rpc import AsyncBitcoinRPC, RPCError

__all__ = [
    "ESTIMATES",
    "MIN_SHARE",
    "EstimateUnavailable",
    "FeeEstimate",
    "MempoolHealth",
    "fee_estimate",
    "mempool_health",
    "mempool_share",
]

ESTIMATES = (
    *(("block_policy", target) for target in (2, 4, 6, 12, 24, 48, 144, 504, 1008)),
    ("mempool_policy", 2),
)
"""Each (estimator, target) worth storing; the targets are the ones Core's wallet offers."""

MIN_SHARE = 0.75  # the node's limit: below this mempool_share, mempool_policy has no answer
WRONG_ARGUMENTS = -1  # RPC error code: a node older than 32 doesn't know the options


class EstimateUnavailable(Exception):
    """The estimator has no answer right now, or the node is too old to have it."""


@dataclass(frozen=True, slots=True)
class FeeEstimate:
    """One estimator's answer, in sat/vB.

    Attributes:
        estimator: "block_policy" or "mempool_policy".
        target: Blocks the transaction may wait, as asked.
        blocks: The target the answer is for: block_policy shortens a long one until it has
            enough history, mempool_policy always answers for 2.
        economical: The lower fee rate; mempool_policy's is 75% of the way down the next block.
        conservative: The higher fee rate; mempool_policy's is halfway down the next block.
    """

    estimator: str
    target: int
    blocks: int
    economical: float
    conservative: float


@dataclass(frozen=True, slots=True)
class MempoolHealth:
    """How much of one block the mempool held before it was mined.

    Attributes:
        height: The block's height.
        block_weight: The weight of its transactions, without the coinbase.
        mempool_txs_weight: The weight of those that were in the mempool.
    """

    height: int
    block_weight: int
    mempool_txs_weight: int


async def fee_estimate(rpc: AsyncBitcoinRPC, estimator: str, target: int = 2) -> FeeEstimate:
    """Ask one estimator for both of its fee rates.

    Args:
        rpc: The node.
        estimator: "block_policy" or "mempool_policy".
        target: Blocks the transaction may wait, 1 to 1008.

    Raises:
        EstimateUnavailable: The estimator has no answer, or the node is older than Core 32.
    """
    answers = []
    for mode in ("economical", "conservative"):
        answer = await _ask(rpc, estimator, target, mode)
        if "feerate" not in answer:
            raise EstimateUnavailable("; ".join(answer["errors"]))
        answers.append(answer)
    economical, conservative = (btc_to_sats(a["feerate"]) / 1000 for a in answers)  # BTC/kvB
    return FeeEstimate(estimator, target, answers[0]["blocks"], economical, conservative)


async def mempool_health(rpc: AsyncBitcoinRPC) -> list[MempoolHealth]:
    """The last 6 blocks, newest first; fewer if the node was recently off."""
    answer = await _ask(rpc, "block_policy", 2, "economical")  # any question brings them along
    return [
        MempoolHealth(b["block_height"], b["block_weight"], b["mempool_txs_weight"])
        for b in answer["mempool_health_statistics"]
    ]


def mempool_share(health: Sequence[MempoolHealth]) -> float:
    """How much of the blocks' weight was in the mempool first, 0 to 1; 1 if nothing was mined."""
    mined = sum(block.block_weight for block in health)
    return sum(block.mempool_txs_weight for block in health) / mined if mined else 1.0


async def _ask(rpc: AsyncBitcoinRPC, estimator: str, target: int, mode: str) -> dict[str, Any]:
    options = {"fee_rate_estimator": estimator, "verbosity": 2}
    try:
        return await rpc.call("estimatesmartfee", target, mode, options)
    except RPCError as e:
        if e.code != WRONG_ARGUMENTS:
            raise
        message = "mempool_policy and mempool health need Bitcoin Core 32 or newer"
        raise EstimateUnavailable(message) from None
