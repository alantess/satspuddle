"""Benchmarks for looking up input values from the live node.

Kept out of tests/ (pytest's testpaths) so the normal test run stays fast.

Typical usage example:

    uv run pytest benchmarks/
"""

import anyio
import pytest

from satspuddle.tx.fetch import get_parsed_transaction, get_raw_transaction, input_values
from satspuddle.tx.parser import parse_transaction
from satspuddle.tx.transaction import Transaction

# Block 709,650: 106 inputs spending outputs of 103 different transactions.
TXID_106_INPUTS = "2250615135b7190446e4e4866ec16c6ca8dc27709203c425a69c9e8b3b1dd8f2"
FEE = 77_512  # satoshis, as reported by the node


def clear_caches() -> None:
    get_raw_transaction.cache_clear()
    get_parsed_transaction.cache_clear()


@pytest.fixture(scope="module")
def tx_106_inputs() -> Transaction:
    return parse_transaction(anyio.run(get_raw_transaction, TXID_106_INPUTS))


def test_input_values_106_inputs(benchmark, tx_106_inputs):
    """Look up the value of every input, with an empty cache each round."""
    values = benchmark.pedantic(
        lambda: anyio.run(input_values, tx_106_inputs),
        setup=clear_caches,  # time the fetches, not the cache
        rounds=10,
        warmup_rounds=1,
    )
    assert tx_106_inputs.tx_in_count == 106
    assert tx_106_inputs.fee(values) == FEE


def test_input_values_106_inputs_cached(benchmark, tx_106_inputs):
    """The same lookup with every previous transaction already in the cache."""
    # No fetches, so this times what's left: cache lookups and the task group.
    anyio.run(input_values, tx_106_inputs)  # fill the cache
    values = benchmark(lambda: anyio.run(input_values, tx_106_inputs))
    assert tx_106_inputs.fee(values) == FEE
