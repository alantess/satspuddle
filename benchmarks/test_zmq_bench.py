"""Benchmarks for decoding the node's live ZMQ notifications.

The fixture records real traffic first (up to 200 transactions or 20 seconds); each
benchmark then decodes a fixed batch of 100, repeating recorded messages if fewer came,
so results compare across runs whatever the network's traffic.

Typical usage example:

    uv run pytest benchmarks/test_zmq_bench.py
"""

from collections.abc import Iterable
from itertools import cycle, islice

import anyio
import pytest

from satspuddle.tx.parser import parse_transaction
from satspuddle.utils.zmq_client import (
    SequenceEvent,
    SequenceLabel,
    Topic,
    ZMQConfig,
    ZMQSubscriber,
)

MAX_TXS = 200
MAX_SECONDS = 20
BATCH = 100


async def _record() -> list:
    messages = []
    rawtx_count = 0
    async with ZMQSubscriber(ZMQConfig.from_env(), [Topic.SEQUENCE, Topic.RAWTX]) as sub:
        with anyio.move_on_after(MAX_SECONDS):
            async for msg in sub:
                messages.append(msg)
                rawtx_count += msg.topic is Topic.RAWTX
                if rawtx_count >= MAX_TXS:
                    break
    return messages


def _batch[T](items: Iterable[T]) -> list[T]:
    return list(islice(cycle(list(items)), BATCH))


@pytest.fixture(scope="module")
def recorded():
    messages = anyio.run(_record)
    if not any(m.topic is Topic.RAWTX for m in messages):
        pytest.fail(f"no rawtx message from the node in {MAX_SECONDS}s: is ZMQ up?")
    return messages


def test_decode_sequence_events_zmq(benchmark, recorded):
    bodies = _batch(m.body for m in recorded if m.topic is Topic.SEQUENCE)
    events = benchmark(lambda: [SequenceEvent.parse(body) for body in bodies])
    assert all(isinstance(e.label, SequenceLabel) for e in events)


def test_parse_transactions_zmq(benchmark, recorded):
    raw = _batch(m.body.hex() for m in recorded if m.topic is Topic.RAWTX)
    txs = benchmark(lambda: [parse_transaction(r) for r in raw])

    # Each rawtx should have an "added" sequence event with the same txid (display order).
    added = {
        e.hash
        for e in (SequenceEvent.parse(m.body) for m in recorded if m.topic is Topic.SEQUENCE)
        if e.label is SequenceLabel.TX_ADDED
    }
    matched = sum(tx.id() in added for tx in txs)
    assert matched >= 0.9 * len(txs)  # the two topics are separate sockets: edges may differ
