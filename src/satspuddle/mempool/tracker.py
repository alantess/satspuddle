"""Follow the node's mempool live: seed it over RPC, then apply ZMQ ``sequence`` events.

The seed reads ``getrawmempool true`` (the entries E), then ``getrawmempool false true``
(the txids T and the mempool sequence S); a transaction in E but not T left meanwhile, one
in T but not E is fetched alone. Every A/R event numbered below S is already in the seed.
Mined transactions leave without an R event: the block's C event removes them. Each block
yields a ``BlockUpdate``: the block, the mempool stats just before it, and every exit since
the previous block. ZMQ loss (counter gaps, a node restart) triggers a re-seed; the exits
of transactions that left unseen are lost.

Typical usage example:

    async with ZMQSubscriber(ZMQConfig.from_env(), [Topic.SEQUENCE]) as sub:
        tracker = MempoolTracker(rpc)
        async for update in tracker.updates(sub):
            print(update.height, update.stats, len(update.exits))
"""

from collections.abc import AsyncIterator
from dataclasses import dataclass

from satspuddle.block.block import Block
from satspuddle.mempool.mempool import (
    MempoolEntry,
    MempoolExit,
    MempoolStats,
    fetch_mempool,
    mempool_stats,
)
from satspuddle.utils.encoding import hash_to_hex
from satspuddle.utils.log import get_logger
from satspuddle.utils.rpc import AsyncBitcoinRPC, RPCError
from satspuddle.utils.zmq_client import SequenceEvent, SequenceLabel, Topic, ZMQSubscriber

__all__ = ["BlockUpdate", "MempoolTracker"]

log = get_logger("mempool")

TX_NOT_IN_MEMPOOL = -5  # RPC error code: the transaction left before we asked


@dataclass(frozen=True, slots=True)
class BlockUpdate:
    """What changed with one block.

    Attributes:
        height: The block's height.
        block: The block.
        stats: The mempool just before the block; None if the tracker wasn't in sync for it.
        exits: Every exit since the previous update, this block's mined ones included.
    """

    height: int
    block: Block
    stats: MempoolStats | None
    exits: tuple[MempoolExit, ...]


class MempoolTracker:
    """A live copy of the node's mempool, kept current by ZMQ ``sequence`` events.

    Attributes:
        entries: Every waiting transaction, by txid.
        tip: The hash of the block the mempool sits on, display order.
        height: That block's height.
        next_seq: A/R events with a lower mempool sequence are already applied.
    """

    def __init__(self, rpc: AsyncBitcoinRPC) -> None:
        self.entries: dict[str, MempoolEntry] = {}
        self.tip = ""
        self.height = -1
        self.next_seq = 0
        self._rpc = rpc
        self._exits: list[MempoolExit] = []

    async def seed(self) -> None:
        """Load the whole mempool from the node; also how the tracker resyncs."""
        while True:
            info = await self._rpc.call("getblockchaininfo")
            fetched = await fetch_mempool(self._rpc)  # E first, then (T, S)
            snapshot = await self._rpc.call("getrawmempool", False, True)
            after = await self._rpc.call("getblockchaininfo")
            if after["bestblockhash"] == info["bestblockhash"]:
                break
            log.info("a block arrived during the seed: seeding again")
        txids = set(snapshot["txids"])
        for txid in txids - fetched.keys():  # arrived between E and T
            if (entry := await self._entry(txid)) is not None:
                fetched[txid] = entry
        if vanished := len(self.entries.keys() - txids):
            log.warning("%d transactions left unseen while out of sync: no exit rows", vanished)
        self.entries = {txid: entry for txid, entry in fetched.items() if txid in txids}
        self.next_seq = snapshot["mempool_sequence"]
        self.tip, self.height = info["bestblockhash"], info["blocks"]
        log.info("seeded %d transactions at height %d", len(self.entries), self.height)

    async def apply(self, event: SequenceEvent, time: int) -> BlockUpdate | None:
        """Apply one event; a block connected on our tip returns its update.

        Args:
            event: The next sequence event, in the order the node sent them.
            time: When it arrived, unix seconds.
        """
        if event.label is SequenceLabel.BLOCK_CONNECTED:
            return await self._connect(event.hash, time)
        if event.label is SequenceLabel.BLOCK_DISCONNECTED:
            await self._disconnect(event.hash)
            return None
        seq = event.mempool_seq
        if seq is None or seq < self.next_seq:  # already in the seed
            return None
        self.next_seq = seq + 1
        if event.label is SequenceLabel.TX_ADDED:
            if (entry := await self._entry(event.hash)) is not None:
                self.entries[event.hash] = entry
        elif (entry := self.entries.pop(event.hash, None)) is not None:
            self._exits.append(MempoolExit.of(entry, time, mined=False))
        return None

    def take_exits(self) -> tuple[MempoolExit, ...]:
        """The exits since the last call, oldest first."""
        exits, self._exits = tuple(self._exits), []
        return exits

    async def updates(self, sub: ZMQSubscriber) -> AsyncIterator[BlockUpdate]:
        """Seed, then apply every ``sequence`` message; yield an update per block."""
        msg = await sub.recv()  # ZMQ drops messages until the subscription is live: wait
        await self.seed()
        seen = sub.dropped.total()
        while True:
            if sub.dropped.total() != seen:
                log.warning("missed ZMQ messages: seeding again")
                await self.seed()
                seen = sub.dropped.total()
            if msg.topic is Topic.SEQUENCE:
                event = SequenceEvent.parse(msg.body)
                if (update := await self.apply(event, msg.received_ns // 10**9)) is not None:
                    yield update
            msg = await sub.recv()

    async def _entry(self, txid: str) -> MempoolEntry | None:
        """One entry from the node; None if it already left (its R event will be a no-op)."""
        try:
            return MempoolEntry.from_rpc(txid, await self._rpc.call("getmempoolentry", txid))
        except RPCError as e:
            if e.code != TX_NOT_IN_MEMPOOL:
                raise
            return None

    async def _connect(self, block_hash: str, time: int) -> BlockUpdate:
        block = Block.deserialize(await self._rpc.rest(f"block/{block_hash}.bin"))
        if hash_to_hex(block.header.hash_prev_block) != self.tip:
            height = (await self._rpc.call("getblockheader", block_hash))["height"]
            if block_hash != self.tip and height > self.height:  # missed block(s), or a reorg
                log.warning(
                    "block %d does not extend our tip %d: seeding again", height, self.height
                )
                await self.seed()
            return BlockUpdate(height, block, None, self.take_exits())  # == tip: before the seed
        height = self.height + 1
        stats = mempool_stats(height, time, self.entries.values())  # what the miner chose from
        for tx in block.transactions[1:]:
            if (entry := self.entries.pop(tx.id(), None)) is not None:
                self._exits.append(MempoolExit.of(entry, time, mined=True))
        self.tip, self.height = block_hash, height
        await self._refresh()
        return BlockUpdate(height, block, stats, self.take_exits())

    async def _disconnect(self, block_hash: str) -> None:
        if block_hash != self.tip:  # disconnected before the seed
            return
        self.tip = (await self._rpc.call("getblockheader", block_hash))["previousblockhash"]
        self.height -= 1
        log.warning("reorg: block %s disconnected, tip now %d", block_hash, self.height)

    async def _refresh(self) -> None:
        """Update the tracked entries' chunk fields, which change as children come and go."""
        fresh = await fetch_mempool(self._rpc)  # untracked txids wait for their A events
        self.entries = {txid: fresh.get(txid, entry) for txid, entry in self.entries.items()}
