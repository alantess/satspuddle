"""Blocks and their headers: the 80 bytes that are hashed for proof of work and chained by hash.

A header commits to the previous block (``hash_prev_block``) and to the block's
transactions (``hash_merkle_root``). Its double SHA-256 is the block hash, which must
be below the target encoded in ``bits``. Hashes are stored in internal byte order, as
serialized; ``hash()`` and ``id()`` give the display order the node and explorers use.

Typical usage example:

    header = BlockHeader.deserialize(raw)
    header.id()  # "000000000019d6689c085ae165831e934ff763ae46a2a6c172b3f1b60a8ce26f"
    header.serialize() == raw

    block = Block.deserialize(bytes.fromhex(rpc_getblock_hex))
    block.has_valid_merkle_root, block.weight(), block.coinbase
"""

from dataclasses import dataclass
from io import BytesIO
from typing import Self

from satspuddle.block.constants import (
    BITS_MASK,
    BITS_SIGN,
    HEADER_SIZE,
    MAX_BLOCK_WEIGHT,
    MAX_TARGET,
)
from satspuddle.hash.hashes import double_sha256
from satspuddle.hash.merkle import compute_merkle_root
from satspuddle.tx.constants import WITNESS_SCALE_FACTOR
from satspuddle.tx.parser import read_transaction
from satspuddle.tx.transaction import Transaction
from satspuddle.utils.constants import HASH_SIZE, INT32_RANGE, UINT32_RANGE
from satspuddle.utils.encoding import (
    encode_varint,
    hash_to_hex,
    int_to_little_endian,
    little_endian_to_int,
    read_varint,
)
from satspuddle.utils.helpers import check_range, check_size, read_exact
from satspuddle.utils.log import get_logger, log_error

__all__ = ["Block", "BlockHeader", "bits_to_target"]

log = get_logger("block")


def bits_to_target(bits: int) -> int:
    """Decode compact bits into the 256-bit target, as Core's SetCompact does.

    Args:
        bits: The compact form: 1-byte exponent, then a 3-byte mantissa.
    """
    exponent = bits >> 24
    mantissa = bits & BITS_MASK
    if exponent <= 3:
        target = mantissa >> (8 * (3 - exponent))
    else:
        target = mantissa << (8 * (exponent - 3))
    if mantissa and bits & BITS_SIGN:
        raise log_error(log, ValueError(f"bits {bits:#010x} encode a negative target"))
    if mantissa and (
        exponent > 34
        or (mantissa > 0xFF and exponent > 33)
        or (mantissa > 0xFFFF and exponent > 32)
    ):
        raise log_error(log, ValueError(f"bits {bits:#010x} overflow 256 bits"))
    return target


@dataclass(frozen=True, slots=True)
class BlockHeader:
    """A block header, laid out as serialized (Core's CBlockHeader).

    Attributes:
        version: Block version, a signed 32-bit int; also signals soft forks (BIP 9).
        hash_prev_block: The previous block's hash, internal byte order.
        hash_merkle_root: Merkle root of the block's transactions, internal byte order.
        time: Unix timestamp set by the miner.
        bits: The target, in compact form.
        nonce: The number miners vary to find a hash below the target.
    """

    version: int  # int32_t
    hash_prev_block: bytes  # uint256
    hash_merkle_root: bytes  # uint256
    time: int  # uint32_t
    bits: int  # uint32_t
    nonce: int  # uint32_t

    def __post_init__(self) -> None:
        check_range("version", self.version, INT32_RANGE)
        check_size("hash_prev_block", self.hash_prev_block, HASH_SIZE)
        check_size("hash_merkle_root", self.hash_merkle_root, HASH_SIZE)
        check_range("time", self.time, UINT32_RANGE)
        check_range("bits", self.bits, UINT32_RANGE)
        check_range("nonce", self.nonce, UINT32_RANGE)

    @property
    def is_null(self) -> bool:
        return self.bits == 0

    def serialize(self) -> bytes:
        return b"".join(
            (
                int_to_little_endian(self.version, 4, signed=True),
                self.hash_prev_block,
                self.hash_merkle_root,
                int_to_little_endian(self.time, 4),
                int_to_little_endian(self.bits, 4),
                int_to_little_endian(self.nonce, 4),
            )
        )

    @classmethod
    def deserialize(cls, data: bytes) -> Self:
        """Parse a serialized header: exactly 80 bytes."""
        check_size("block header", data, HEADER_SIZE)
        return cls(
            version=little_endian_to_int(data[0:4], signed=True),
            hash_prev_block=bytes(data[4:36]),
            hash_merkle_root=bytes(data[36:68]),
            time=little_endian_to_int(data[68:72]),
            bits=little_endian_to_int(data[72:76]),
            nonce=little_endian_to_int(data[76:80]),
        )

    @property
    def target(self) -> int:
        return bits_to_target(self.bits)

    @property
    def difficulty(self) -> float:
        """How many times harder than difficulty 1 (MAX_TARGET); Core's GetDifficulty."""
        target = self.target
        if target == 0:
            raise log_error(log, ValueError(f"bits {self.bits:#010x} encode a zero target"))
        return MAX_TARGET / target

    def hash(self) -> bytes:
        return double_sha256(self.serialize())[::-1]

    def id(self) -> str:
        return self.hash().hex()

    def __repr__(self) -> str:
        return (
            f"BlockHeader(hash={self.id()}, prev={hash_to_hex(self.hash_prev_block)},"
            f" version={self.version:#x}, time={self.time}, bits={self.bits:#010x},"
            f" nonce={self.nonce})"
        )


@dataclass(frozen=True, slots=True)
class Block:
    """A block: its header and its transactions, coinbase first (Core's CBlock).

    Attributes:
        header: The 80-byte header; its Merkle root commits to the transactions.
        transactions: The coinbase, then every other transaction, in block order.
    """

    header: BlockHeader
    transactions: tuple[Transaction, ...]

    def __post_init__(self) -> None:
        if not self.transactions:
            raise log_error(log, ValueError("a block has at least one transaction: the coinbase"))
        if not self.transactions[0].is_coinbase:
            raise log_error(log, ValueError("a block's first transaction must be its coinbase"))
        if any(tx.is_coinbase for tx in self.transactions[1:]):
            raise log_error(log, ValueError("a block has exactly one coinbase transaction"))

    @property
    def coinbase(self) -> Transaction:
        return self.transactions[0]

    @property
    def tx_count(self) -> int:
        return len(self.transactions)

    def _serialize(self, with_witness: bool) -> bytes:
        txs = (
            tx.serialized() if with_witness else tx.serialized_legacy() for tx in self.transactions
        )
        return b"".join((self.header.serialize(), encode_varint(self.tx_count), *txs))

    def serialize(self) -> bytes:
        return self._serialize(with_witness=True)

    def size(self) -> int:
        """Bytes on the wire, witnesses included (getblock's ``size``)."""
        return len(self.serialize())

    def base_size(self) -> int:
        """Bytes without witness data (getblock's ``strippedsize``)."""
        return len(self._serialize(with_witness=False))

    def weight(self) -> int:
        """BIP 141 weight: non-witness bytes count 4 times, witness bytes once."""
        return self.base_size() * (WITNESS_SCALE_FACTOR - 1) + self.size()

    def vsize(self) -> int:
        return -(-self.weight() // WITNESS_SCALE_FACTOR)  # weight / 4, rounded up

    @property
    def within_weight_limit(self) -> bool:
        return self.weight() <= MAX_BLOCK_WEIGHT

    @classmethod
    def deserialize(cls, data: bytes) -> Self:
        """Parse a serialized block: header, tx count varint, then each transaction."""
        stream = BytesIO(data)
        header = BlockHeader.deserialize(read_exact(stream, HEADER_SIZE, "block header"))
        txs = tuple(read_transaction(stream) for _ in range(read_varint(stream)))
        if stream.read(1):
            raise log_error(log, ValueError("Extra bytes after block"))
        return cls(header, txs)

    def _merkle(self) -> tuple[bytes, bool]:
        return compute_merkle_root([tx.hash()[::-1] for tx in self.transactions])

    def merkle_root(self) -> bytes:
        """The Merkle root of the transactions, internal byte order like the header's."""
        return self._merkle()[0]

    @property
    def has_valid_merkle_root(self) -> bool:
        root, mutated = self._merkle()
        return root == self.header.hash_merkle_root and not mutated

    def hash(self) -> bytes:  # a block is identified by its header's hash
        return self.header.hash()

    def id(self) -> str:
        return self.header.id()

    def __repr__(self) -> str:
        return f"Block(hash={self.id()}, txs={self.tx_count})"
