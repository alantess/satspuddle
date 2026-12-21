"""Test helper: small fake blocks, written the way Bitcoin Core stores them on disk.

A blk file holds blocks and a rev file holds undo data: the outputs each block spent. Both
are a series of records, XORed with the 8-byte key in xor.dat.

Typical usage example:

    chain = make_chain(Random(1), 50)
    write_file(folder / "blk00000.dat", [block_record(fake) for fake in chain])
    write_file(folder / "rev00000.dat", [undo_record(fake) for fake in chain[1:]])
"""

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from random import Random

from satspuddle.block.block import Block, BlockHeader
from satspuddle.hash.hashes import double_sha256
from satspuddle.hash.merkle import compute_merkle_root
from satspuddle.script.script import Script, ScriptWitness
from satspuddle.tx.transaction import CoinbaseInput, Outpoint, Transaction, TxIn, TxOut
from satspuddle.utils.constants import COIN
from satspuddle.utils.encoding import encode_varint

MAGIC = bytes.fromhex("f9beb4d9")  # mainnet
EASY_BITS = 0x207FFFFF  # about every second nonce is a valid proof of work
NO_XOR = bytes(8)


@dataclass(frozen=True)
class FakeBlock:
    """A block with everything needed to store it and to work out its fees.

    Attributes:
        block: The block itself.
        undo: Its undo data, without the checksum.
        input_values: What each non-coinbase transaction's inputs spend, for tx_fees.
    """

    block: Block
    undo: bytes
    input_values: list[list[int]]

    @property
    def hash(self) -> bytes:
        return self.block.hash()[::-1]  # internal byte order, as prev_hash stores it


def core_varint(n: int) -> bytes:
    """Core's VARINT, used only in undo data: 7 bits per byte, high bits first."""
    out = [n & 0x7F]
    while n > 0x7F:
        n = (n >> 7) - 1
        out.append(n & 0x7F | 0x80)
    return bytes(reversed(out))


def compress_amount(value: int) -> int:
    """Core's CompressAmount: drops trailing zeros and stores how many there were."""
    if value == 0:
        return 0
    zeros = 0
    while value % 10 == 0 and zeros < 9:
        value //= 10
        zeros += 1
    if zeros == 9:
        return 1 + (value - 1) * 10 + 9
    return 1 + (value // 10 * 9 + value % 10 - 1) * 10 + zeros


def spent_output(rng: Random, value: int) -> bytes:
    """One spent output in undo format, with a random height and script type."""
    height = rng.choice([0, 1, 5000])
    version = b"\0" if height else b""  # Core writes this byte only above height 0
    kind = rng.randrange(7)
    if kind < 6:  # a standard script, stored as just its hash or key
        script = core_varint(kind) + rng.randbytes(20 if kind < 2 else 32)
    else:
        size = rng.choice([0, 30, 300])
        script = core_varint(size + 6) + rng.randbytes(size)
    return core_varint(height * 2) + version + core_varint(compress_amount(value)) + script


def make_transaction(rng: Random) -> tuple[Transaction, list[int]]:
    """A random transaction, legacy or SegWit, and the values its inputs spend."""
    values = [
        rng.choice([546, COIN, rng.randrange(1, 100 * COIN)]) for _ in range(rng.choice([1, 2, 5]))
    ]
    segwit = rng.random() < 0.5
    inputs = tuple(
        TxIn(
            Outpoint(rng.randbytes(32), rng.randrange(10)),
            Script(rng.randbytes(rng.choice([0, 107]))),
            witness=ScriptWitness((rng.randbytes(64),)) if segwit else ScriptWitness(),
        )
        for _ in values
    )
    paid = sum(values) - rng.randrange(min(sum(values), 100_000))  # the rest is the fee
    change = rng.randrange(paid + 1)
    outputs = (
        TxOut(paid - change, Script(rng.randbytes(25))),
        TxOut(change, Script(rng.randbytes(34))),
    )
    return Transaction(2, inputs, outputs, 0), values


def make_block(rng: Random, prev_hash: bytes, tx_count: int) -> FakeBlock:
    """A block with a valid Merkle root and proof of work; tx_count includes the coinbase."""
    coinbase = Transaction(
        1, (CoinbaseInput(rng.randbytes(8)),), (TxOut(50 * COIN, Script(b"\x51")),), 0
    )
    made = [make_transaction(rng) for _ in range(tx_count - 1)]
    txs = (coinbase, *(tx for tx, _ in made))
    input_values = [values for _, values in made]
    root, _ = compute_merkle_root([tx.hash()[::-1] for tx in txs])

    nonce = 0
    while True:
        header = BlockHeader(0x20000000, prev_hash, root, 1_600_000_000, EASY_BITS, nonce)
        if int.from_bytes(header.hash()) <= header.target:
            break
        nonce += 1

    undo = encode_varint(len(made)) + b"".join(
        encode_varint(len(values)) + b"".join(spent_output(rng, value) for value in values)
        for values in input_values
    )
    return FakeBlock(Block(header, txs), undo, input_values)


def make_chain(rng: Random, count: int) -> list[FakeBlock]:
    """Blocks at heights 0 to count - 1, each on top of the one before."""
    chain: list[FakeBlock] = []
    prev_hash = bytes(32)  # genesis has no parent
    for height in range(count):
        tx_count = 1 if height == 0 else rng.choice([1, 2, 3, 8])
        chain.append(make_block(rng, prev_hash, tx_count))
        prev_hash = chain[-1].hash
    return chain


def block_record(fake: FakeBlock) -> bytes:
    raw = fake.block.serialize()
    return MAGIC + len(raw).to_bytes(4, "little") + raw


def undo_record(fake: FakeBlock) -> bytes:
    checksum = double_sha256(fake.block.header.hash_prev_block + fake.undo)
    return MAGIC + len(fake.undo).to_bytes(4, "little") + fake.undo + checksum


def write_file(path: Path, records: Iterable[bytes], key: bytes = NO_XOR) -> None:
    data = b"".join(records)
    path.write_bytes(bytes(byte ^ key[i % len(key)] for i, byte in enumerate(data)))
