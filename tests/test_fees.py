"""Tests for per-block fee stats: hand-built percentiles and subsidies, then whole blocks
checked against the node's getblockstats (BTC_RPC_* env vars); those never skip, so
without a reachable node they fail.

Typical usage example:

    uv run pytest tests/test_fees.py
"""

import pytest
from node import node_call, node_rest

from btc.block.block import Block
from btc.block.fees import (
    TxFee,
    block_fee_stats,
    block_subsidy,
    feerate_percentiles,
    prevout_values,
    spent_values,
    tx_fees,
    weighted_percentiles,
)
from btc.utils.constants import COIN


def test_feerate_is_whole_sats_per_vbyte_rounded_down():
    assert TxFee("", fee=1000, weight=561).feerate == 7  # 1000 sat / 140.25 vB


def test_feerate_percentiles_are_weighted():
    # Rates 1, 2, 3 sat/vB covering 10%, 40%, 50% of the weight.
    fees = [TxFee("", 1500, 2000), TxFee("", 100, 400), TxFee("", 800, 1600)]
    assert feerate_percentiles(fees) == (1, 2, 2, 3, 3)
    assert feerate_percentiles([]) == (0, 0, 0, 0, 0)


def test_weighted_percentiles_of_floats():
    pairs = [(2.5, 30), (0.25, 10), (1.0, 60)]  # any order: sorted by value
    assert weighted_percentiles(pairs) == (0.25, 1.0, 1.0, 2.5, 2.5)
    assert weighted_percentiles([]) == ()


@pytest.mark.parametrize(
    ("height", "subsidy"),
    [(0, 50 * COIN), (209_999, 50 * COIN), (210_000, 25 * COIN), (840_000, 3.125 * COIN),
     (64 * 210_000, 0)],
)  # fmt: skip
def test_block_subsidy_halves(height, subsidy):
    assert block_subsidy(height) == subsidy


@pytest.mark.parametrize("height", [481_824, 840_000])  # first SegWit block; 4th halving
def test_block_fee_stats_match_getblockstats(height):
    block_hash = node_call("getblockhash", height)
    block = Block.deserialize(bytes.fromhex(node_call("getblock", block_hash, 0)))
    fees = tx_fees(block, prevout_values(node_call("getblock", block_hash, 3)))
    stats = block_fee_stats(height, fees)

    core = node_call("getblockstats", height)
    assert (
        stats.tx_count, stats.subsidy, stats.total_fee, stats.total_weight,
        stats.min_feerate, stats.max_feerate, stats.avg_feerate, list(stats.feerate_percentiles),
    ) == (
        core["txs"], core["subsidy"], core["totalfee"], core["total_weight"],
        core["minfeerate"], core["maxfeerate"], core["avgfeerate"], core["feerate_percentiles"],
    )  # fmt: skip


def test_tx_fees_needs_values_for_every_tx():
    block_hash = node_call("getblockhash", 170)
    block = Block.deserialize(bytes.fromhex(node_call("getblock", block_hash, 0)))
    with pytest.raises(ValueError, match="expected input values for 1 txs, got 0"):
        tx_fees(block, [])


def test_spent_values_match_getblock_prevouts():  # REST binary == getblock 3 JSON
    block_hash = node_call("getblockhash", 481_824)
    expected = prevout_values(node_call("getblock", block_hash, 3))
    assert spent_values(node_rest(f"spenttxouts/{block_hash}.bin")) == expected


def test_spent_values_rejects_truncated_data():
    one_output = bytes([1, 1]) + bytes(8) + bytes([5])  # script length 5, no script bytes
    with pytest.raises(ValueError, match="spent outputs: read 16 of 11 bytes"):
        spent_values(one_output)
