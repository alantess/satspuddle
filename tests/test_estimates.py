"""Tests for the node's fee estimates and mempool health: canned answers first, then the live
node (BTC_RPC_* env vars). The live test never skips, so without a reachable node it fails.

Typical usage example:

    uv run pytest tests/test_estimates.py
"""

from typing import Any, cast

import anyio
import pytest
from node import node_run

from satspuddle.mempool.estimates import (
    MIN_SHARE,
    EstimateUnavailable,
    FeeEstimate,
    MempoolHealth,
    fee_estimate,
    mempool_health,
    mempool_share,
)
from satspuddle.utils.rpc import AsyncBitcoinRPC, RPCError


def fake_rpc(answers: dict[tuple[str, str], Any]) -> AsyncBitcoinRPC:
    """A node whose estimatesmartfee answers (estimator, mode) questions, and only those."""

    class FakeRPC:
        async def call(self, method: str, target: int, mode: str, options: dict[str, Any]) -> Any:
            assert method == "estimatesmartfee"
            answer = answers[options["fee_rate_estimator"], mode]
            if isinstance(answer, Exception):
                raise answer
            return answer

    return cast(AsyncBitcoinRPC, FakeRPC())


def test_fee_estimate():
    answers = {
        ("block_policy", "economical"): {"feerate": 2.46e-06, "blocks": 62},  # BTC/kvB
        ("block_policy", "conservative"): {"feerate": 3.3e-06, "blocks": 62},
    }
    estimate = anyio.run(fee_estimate, fake_rpc(answers), "block_policy", 144)
    assert estimate == FeeEstimate("block_policy", 144, 62, economical=0.246, conservative=0.33)


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        ({"errors": ["mempool_policy: Mempool is unreliable"], "blocks": 2}, "unreliable"),
        (RPCError(-1, "estimatesmartfee conf_target\n\nhelp"), "need Bitcoin Core 32 or newer"),
    ],
    ids=["no-answer", "old-node"],
)
def test_unavailable_estimate_raises(answer, message):
    rpc = fake_rpc({("mempool_policy", "economical"): answer})  # no other estimator to ask
    with pytest.raises(EstimateUnavailable, match=message):
        anyio.run(fee_estimate, rpc, "mempool_policy")


def test_mempool_health():
    blocks = [
        {"block_height": 980963, "block_weight": 3991684, "mempool_txs_weight": 450227},
        {"block_height": 980962, "block_weight": 3991667, "mempool_txs_weight": 3024239},
    ]
    answer = {"feerate": 1e-06, "blocks": 2, "mempool_health_statistics": blocks}
    health = anyio.run(mempool_health, fake_rpc({("block_policy", "economical"): answer}))
    assert health == [
        MempoolHealth(980963, 3991684, 450227),
        MempoolHealth(980962, 3991667, 3024239),
    ]
    assert mempool_share(health) == pytest.approx(0.4352, abs=1e-4)
    assert mempool_share([MempoolHealth(1, 0, 0)]) == 1  # nothing but a coinbase


def test_mempool_policy_answers_only_while_the_mempool_is_healthy():
    async def read(rpc: AsyncBitcoinRPC) -> tuple[bool, bool]:
        """(our verdict, whether the node answered); both are False on an older node."""
        if (await rpc.call("getnetworkinfo"))["version"] < 320000:
            with pytest.raises(EstimateUnavailable, match="need Bitcoin Core 32 or newer"):
                await fee_estimate(rpc, "mempool_policy")
            return False, False
        while True:  # a block between the calls would change the health
            tip = await rpc.call("getbestblockhash")
            health = await mempool_health(rpc)
            try:
                answered = (await fee_estimate(rpc, "mempool_policy")).economical > 0
            except EstimateUnavailable:
                answered = False
            if await rpc.call("getbestblockhash") == tip:
                return len(health) == 6 and mempool_share(health) >= MIN_SHARE, answered

    healthy, answered = node_run(read)
    assert answered == healthy
