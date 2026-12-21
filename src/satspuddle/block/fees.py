"""Per-block fee statistics, computed the way Core's ``getblockstats`` does.

A transaction's fee is what its inputs spend minus what its outputs pay. A block stores
only the outputs, so the spent values come from the node: REST ``spenttxouts`` (binary,
fast; ``spent_values``) or ``getblock <hash> 3`` (JSON; ``prevout_values``). Fee rates are
whole sat/vB (``fee * 4 // weight``, as in Core), and the coinbase is left out of every
statistic.

Typical usage example:

    block = Block.deserialize(await rpc.rest(f"block/{block_hash}.bin"))
    fees = tx_fees(block, spent_values(await rpc.rest(f"spenttxouts/{block_hash}.bin")))
    stats = block_fee_stats(height, fees)
    stats.feerate_percentiles  # 10th, 25th, 50th, 75th, 90th, weighted by tx weight
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from io import SEEK_CUR, BytesIO
from typing import Any

from satspuddle.block.block import Block
from satspuddle.tx.constants import WITNESS_SCALE_FACTOR
from satspuddle.utils.constants import COIN
from satspuddle.utils.encoding import little_endian_to_int, read_varint
from satspuddle.utils.helpers import btc_to_sats, read_exact
from satspuddle.utils.log import get_logger, log_error

__all__ = [
    "BlockFeeStats",
    "TxFee",
    "block_fee_stats",
    "block_subsidy",
    "feerate_percentiles",
    "prevout_values",
    "spent_values",
    "tx_fees",
    "weighted_percentiles",
]

log = get_logger("fees")

HALVING_INTERVAL = 210_000
INITIAL_SUBSIDY = 50 * COIN
PERCENTILES = ((1, 10), (1, 4), (1, 2), (3, 4), (9, 10))  # as fractions of the total weight


@dataclass(frozen=True, slots=True)
class TxFee:
    """One transaction's fee and weight.

    Attributes:
        txid: The transaction id, display order.
        fee: Input value minus output value, in satoshis.
        weight: BIP 141 weight.
    """

    txid: str
    fee: int
    weight: int

    @property
    def feerate(self) -> int:
        """Whole sat/vB, rounded down, as getblockstats reports it."""
        return self.fee * WITNESS_SCALE_FACTOR // self.weight


@dataclass(frozen=True, slots=True)
class BlockFeeStats:
    """A block's fee summary; field for field, what getblockstats reports.

    Attributes:
        height: Block height.
        tx_count: Transactions in the block, coinbase included.
        subsidy: Newly minted satoshis the coinbase may claim, on top of the fees.
        total_fee: Sum of all fees, in satoshis.
        total_weight: Sum of the non-coinbase transactions' weights.
        min_feerate: Lowest fee rate, sat/vB.
        max_feerate: Highest fee rate, sat/vB.
        avg_feerate: total_fee over total_weight, sat/vB.
        feerate_percentiles: 10th, 25th, 50th, 75th and 90th percentile fee rates, by weight.
    """

    height: int
    tx_count: int
    subsidy: int
    total_fee: int
    total_weight: int
    min_feerate: int
    max_feerate: int
    avg_feerate: int
    feerate_percentiles: tuple[int, ...]


def block_subsidy(height: int) -> int:
    """50 BTC, halved every 210,000 blocks (Core's GetBlockSubsidy)."""
    halvings = height // HALVING_INTERVAL
    return INITIAL_SUBSIDY >> halvings if halvings < 64 else 0


def prevout_values(info: dict[str, Any]) -> list[list[int]]:
    """Each non-coinbase transaction's input values in satoshis, from getblock verbosity 3."""
    return [[btc_to_sats(vin["prevout"]["value"]) for vin in tx["vin"]] for tx in info["tx"][1:]]


def spent_values(data: bytes) -> list[list[int]]:
    """Each non-coinbase transaction's input values in satoshis, from REST spenttxouts .bin.

    The body is every transaction's spent outputs (a count, then CTxOuts), coinbase first
    with none; only the 8-byte values are read, the scripts are skipped.
    """
    stream = BytesIO(data)
    txs: list[list[int]] = []
    for _ in range(read_varint(stream)):
        values = []
        for _ in range(read_varint(stream)):
            values.append(little_endian_to_int(read_exact(stream, 8, "spent value"), signed=True))
            stream.seek(read_varint(stream), SEEK_CUR)  # skip the script_pubkey
        txs.append(values)
    if stream.tell() != len(data):  # trailing bytes, or a script length past the end
        raise log_error(
            log, ValueError(f"spent outputs: read {stream.tell()} of {len(data)} bytes")
        )
    return txs[1:]


def tx_fees(block: Block, input_values: Sequence[Sequence[int]]) -> list[TxFee]:
    """Fee and weight of every transaction but the coinbase, in block order.

    Args:
        block: The block.
        input_values: For each non-coinbase transaction, the values its inputs spend.
    """
    txs = block.transactions[1:]
    if len(input_values) != len(txs):
        expected, got = len(txs), len(input_values)
        raise log_error(log, ValueError(f"expected input values for {expected} txs, got {got}"))
    return [
        TxFee(tx.id(), tx.fee(values), tx.weight())
        for tx, values in zip(txs, input_values, strict=True)
    ]


def weighted_percentiles[T: (int, float)](pairs: Iterable[tuple[T, int]]) -> tuple[T, ...]:
    """Values at 10/25/50/75/90% of the total weight, smallest first; () when empty.

    Args:
        pairs: (value, weight) pairs, e.g. (fee rate, weight); any order.
    """
    ordered = sorted(pairs)
    total = sum(weight for _, weight in ordered)
    result: list[T] = []
    cumulative = 0
    for value, weight in ordered:
        cumulative += weight
        while len(result) < len(PERCENTILES):
            num, den = PERCENTILES[len(result)]
            if cumulative * den < total * num:  # cumulative < total * num / den, exactly
                break
            result.append(value)
    return tuple(result)


def feerate_percentiles(fees: Sequence[TxFee]) -> tuple[int, ...]:
    """Fee rates at 10/25/50/75/90% of the weight, cheapest first (CalculatePercentilesByWeight)."""
    zeros = (0,) * len(PERCENTILES)
    return weighted_percentiles((fee.feerate, fee.weight) for fee in fees) or zeros


def block_fee_stats(height: int, fees: Sequence[TxFee]) -> BlockFeeStats:
    """Summarize a block's fees, as getblockstats does.

    Args:
        height: The block's height, for the subsidy.
        fees: Every non-coinbase transaction's fee, from tx_fees.
    """
    total_fee = sum(fee.fee for fee in fees)
    total_weight = sum(fee.weight for fee in fees)
    feerates = [fee.feerate for fee in fees]
    return BlockFeeStats(
        height=height,
        tx_count=len(fees) + 1,  # + the coinbase
        subsidy=block_subsidy(height),
        total_fee=total_fee,
        total_weight=total_weight,
        min_feerate=min(feerates, default=0),
        max_feerate=max(feerates, default=0),
        avg_feerate=total_fee * WITNESS_SCALE_FACTOR // total_weight if total_weight else 0,
        feerate_percentiles=feerate_percentiles(fees),
    )
