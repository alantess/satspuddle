"""Async subscriber for Bitcoin Core's ZMQ notifications.

The node pushes each event as it happens: transactions entering the mempool (``rawtx``),
new blocks (``rawblock``, ``hashblock``), and mempool and chain changes (``sequence``).
Every message carries a per-topic counter, so dropped messages are detected and logged.

Environment variables read by ``ZMQConfig.from_env`` (host defaults to BTC_RPC_HOST):
    BTC_ZMQ_RAWBLOCK   endpoint for rawblock (default tcp://<host>:28332)
    BTC_ZMQ_RAWTX      endpoint for rawtx (default tcp://<host>:28333)
    BTC_ZMQ_HASHBLOCK  endpoint for hashblock (default tcp://<host>:28334)
    BTC_ZMQ_SEQUENCE   endpoint for sequence (default tcp://<host>:28335)

Typical usage example:

    async with ZMQSubscriber(ZMQConfig.from_env(), [Topic.SEQUENCE, Topic.RAWTX]) as sub:
        async for msg in sub:
            if msg.topic is Topic.SEQUENCE:
                event = SequenceEvent.parse(msg.body)
"""

import os
import time
from collections import Counter, deque
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Final, Self

import zmq
import zmq.asyncio

from satspuddle.utils.log import get_logger, log_error

__all__ = ["SequenceEvent", "SequenceLabel", "Topic", "ZMQConfig", "ZMQMessage", "ZMQSubscriber"]

log = get_logger("btc_zmq")

DEFAULT_HOST = "127.0.0.1"
_COUNTER_MOD: Final = 2**32  # message counters are uint32 and wrap


class Topic(StrEnum):
    """A Bitcoin Core ZMQ notification topic."""

    RAWBLOCK = "rawblock"
    RAWTX = "rawtx"
    HASHBLOCK = "hashblock"
    SEQUENCE = "sequence"


_DEFAULT_PORTS: Final = {
    Topic.RAWBLOCK: 28332,
    Topic.RAWTX: 28333,
    Topic.HASHBLOCK: 28334,
    Topic.SEQUENCE: 28335,
}


class SequenceLabel(StrEnum):
    """What a ``sequence`` event reports."""

    BLOCK_CONNECTED = "C"
    BLOCK_DISCONNECTED = "D"
    TX_ADDED = "A"
    TX_REMOVED = "R"


@dataclass(frozen=True, slots=True)
class ZMQConfig:
    """The node's ZMQ endpoints.

    Attributes:
        endpoints: The endpoint for each topic, e.g. ``{Topic.RAWTX: "tcp://host:28333"}``.
    """

    endpoints: Mapping[Topic, str]

    @classmethod
    def from_env(cls) -> Self:
        """Build a config from the BTC_ZMQ_* environment variables."""
        host = os.getenv("BTC_RPC_HOST", DEFAULT_HOST)
        return cls(
            {
                topic: os.getenv(f"BTC_ZMQ_{topic.upper()}", f"tcp://{host}:{port}")
                for topic, port in _DEFAULT_PORTS.items()
            }
        )


@dataclass(frozen=True, slots=True)
class ZMQMessage:
    """One notification from the node.

    Attributes:
        topic: The topic it was published on.
        body: The payload: raw transaction or block bytes, a block hash, or a sequence event.
        seq: The topic's message counter, one higher for each message.
        received_ns: When recv() decoded it (not when ZMQ queued it), ns since the epoch.
    """

    topic: Topic
    body: bytes
    seq: int
    received_ns: int


@dataclass(frozen=True, slots=True)
class SequenceEvent:
    """A mempool or chain change, decoded from a ``sequence`` message.

    Attributes:
        hash: The txid or block hash, hex in display order.
        label: What happened.
        mempool_seq: The mempool's own sequence number; only for transaction adds and removes.
    """

    hash: str
    label: SequenceLabel
    mempool_seq: int | None = None

    @classmethod
    def parse(cls, body: bytes) -> Self:
        """Decode a body: 32-byte hash, label byte, then for A/R the 8-byte mempool sequence."""
        if len(body) < 33:
            raise log_error(log, ValueError(f"sequence message too short: {len(body)} bytes"))
        try:
            label = SequenceLabel(chr(body[32]))
        except ValueError:
            raise log_error(log, ValueError(f"unknown sequence label {body[32]:#04x}")) from None
        has_mempool_seq = label in (SequenceLabel.TX_ADDED, SequenceLabel.TX_REMOVED)
        expected = 41 if has_mempool_seq else 33
        if len(body) != expected:
            raise log_error(
                log, ValueError(f"{label.name} message must be {expected} bytes, got {len(body)}")
            )
        mempool_seq = int.from_bytes(body[33:41], "little") if has_mempool_seq else None
        return cls(body[:32].hex(), label, mempool_seq)


class ZMQSubscriber:
    """Receives the node's notifications on the given topics; use as an async context manager.

    Attributes:
        dropped: Messages lost per topic, counted from gaps in the message counters;
            a counter going back (node restart) counts as one.
    """

    def __init__(self, cfg: ZMQConfig, topics: Iterable[Topic]) -> None:
        self._ctx = zmq.asyncio.Context()
        self._poller = zmq.asyncio.Poller()
        self._pending: deque[ZMQMessage] = deque()
        self._last_seq: dict[Topic, int] = {}
        self.dropped: Counter[Topic] = Counter()

        sockets: dict[str, zmq.asyncio.Socket] = {}  # topics on one endpoint share a socket
        for topic in topics:
            endpoint = cfg.endpoints[topic]
            if endpoint not in sockets:
                sock = self._ctx.socket(zmq.SUB)
                sock.setsockopt(zmq.RCVHWM, 0)  # no limit on our side: never drop here
                sock.connect(endpoint)
                self._poller.register(sock, zmq.POLLIN)
                sockets[endpoint] = sock
            sockets[endpoint].subscribe(topic.encode())
            log.debug("subscribed to %s at %s", topic, endpoint)

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        self.close()

    def close(self) -> None:
        self._ctx.destroy(linger=0)

    def __aiter__(self) -> Self:
        return self

    async def __anext__(self) -> ZMQMessage:
        return await self.recv()

    async def recv(self) -> ZMQMessage:
        """Wait for the next message, from whichever topic sends first."""
        while not self._pending:
            for sock, _ in await self._poller.poll():
                self._pending.append(self._decode(await sock.recv_multipart()))
        return self._pending.popleft()

    def _decode(self, parts: list[bytes]) -> ZMQMessage:
        received_ns = time.time_ns()
        if len(parts) != 3:
            raise log_error(log, ValueError(f"expected a 3-part message, got {len(parts)} parts"))
        topic = Topic(parts[0].decode())
        seq = int.from_bytes(parts[2], "little")
        last = self._last_seq.get(topic)
        if last is not None and seq != (last + 1) % _COUNTER_MOD:
            missed = (seq - last - 1) % _COUNTER_MOD
            if missed >= _COUNTER_MOD // 2:  # seq <= last, not across a wrap: a restart
                missed = 1  # what was sent before the restart is unknown: count one
                log.error("%s: counter went back %d -> %d, node restarted?", topic, last, seq)
            else:
                log.error("%s: %d messages dropped (counter %d -> %d)", topic, missed, last, seq)
            self.dropped[topic] += missed
        self._last_seq[topic] = seq
        return ZMQMessage(topic, parts[1], seq, received_ns)
