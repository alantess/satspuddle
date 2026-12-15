"""Transaction data model, laid out as in the serialized format."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import BinaryIO, ClassVar

from btc.hash.hashes import double_sha256
from btc.script.script import Script
from btc.tx.constants import (
    COINBASE_SCRIPT_MAX_SIZE,
    COINBASE_SCRIPT_MIN_SIZE,
    NULL_OUTPOINT_INDEX,
    NULL_OUTPOINT_TXID,
    SEGWIT_FLAG,
    SEGWIT_MARKER,
    SEQUENCE_FINAL,
)
from btc.utils.encoding import encode_varint, int_to_little_endian
from btc.utils.log import get_logger

__all__ = ["CoinbaseInput", "Outpoint", "Transaction", "TxIn", "TxOut"]

TXID_SIZE = 32

INT32 = (-(2**31), 2**31 - 1)
UINT32 = (0, 2**32 - 1)
INT64 = (-(2**63), 2**63 - 1)

log = get_logger("tx")


def read(stream: BinaryIO, n: int) -> bytes:
    data = stream.read(n)
    if len(data) != n:
        err = f"Wanted {n} bytes, but got {len(data)}"
        log.error(err)
        raise ValueError(err)
    return data


def _witness_repr(witness: tuple[bytes, ...]) -> str:
    if not witness:
        return ""
    return ", witness=[" + ", ".join(repr(item.hex()) for item in witness) + "]"


def _serialize_witness(witness: tuple[bytes, ...]) -> bytes:
    """An input's witness stack: the item count, then each item as length + bytes."""
    return encode_varint(len(witness)) + b"".join(encode_varint(len(i)) + i for i in witness)


def _check_range(name: str, value: int, bounds: tuple[int, int]) -> None:
    lo, hi = bounds
    if not lo <= value <= hi:
        raise ValueError(f"{name} must be in [{lo}, {hi}], got {value}")


@dataclass(frozen=True, slots=True)
class Outpoint:
    """A reference to one output of an earlier transaction."""

    txid: bytes  # char[32]
    index: int  # uint32_t

    def __post_init__(self) -> None:
        if len(self.txid) != TXID_SIZE:
            raise ValueError(f"txid must be {TXID_SIZE} bytes, got {len(self.txid)}")
        _check_range("index", self.index, UINT32)

    @property
    def is_null(self) -> bool:
        """True for the outpoint a coinbase input carries in place of a real one."""
        return self.txid == NULL_OUTPOINT_TXID and self.index == NULL_OUTPOINT_INDEX

    def serialize(self) -> bytes:
        return self.txid + int_to_little_endian(self.index, 4)

    def __repr__(self) -> str:
        return f"Outpoint(txid={self.txid[::-1].hex()}, index={self.index})"

    def __str__(self) -> str:
        """``txid:index``, the usual short form, with the txid in display order."""
        return f"{self.txid[::-1].hex()}:{self.index}"


NULL_OUTPOINT = Outpoint(NULL_OUTPOINT_TXID, NULL_OUTPOINT_INDEX)


@dataclass(frozen=True, slots=True)
class TxIn:
    """An input spending an earlier output.

    ``witness`` is the input's witness stack (Bitcoin Core's ``CTxIn::scriptWitness``):
    empty for a legacy input. Like in Core, it is not serialized with the input but by
    the transaction, after all the outputs.
    """

    previous_output: Outpoint
    script_sig: Script
    sequence: int = SEQUENCE_FINAL  # uint32_t
    witness: tuple[bytes, ...] = ()

    def __post_init__(self) -> None:
        if self.previous_output.is_null:
            raise ValueError("an input with the null outpoint is a CoinbaseInput")
        _check_range("sequence", self.sequence, UINT32)

    @property
    def script_bytes(self) -> int:
        """Length of ``script_sig``, serialized as a compactSize before it."""
        return len(self.script_sig.raw)

    def serialize(self) -> bytes:
        """The input without its witness, which the transaction serializes."""
        return (
            self.previous_output.serialize()
            + encode_varint(self.script_bytes)
            + self.script_sig.raw
            + int_to_little_endian(self.sequence, 4)
        )

    def __repr__(self) -> str:
        return (
            f"TxIn(prev={self.previous_output}, script_sig={self.script_sig.raw.hex()!r},"
            f" sequence={self.sequence:#010x}{_witness_repr(self.witness)})"
        )


@dataclass(frozen=True, slots=True)
class CoinbaseInput:
    """The first transaction in a block, called the coinbase transaction, must have exactly one input, called a coinbase.
    The coinbase input currently has the following format."""

    previous_output: ClassVar[Outpoint] = NULL_OUTPOINT

    coinbase: bytes
    sequence: int = SEQUENCE_FINAL  # uint32_t
    # In a block with SegWit transactions, one 32-byte item: the witness reserved value.
    witness: tuple[bytes, ...] = ()

    def __post_init__(self) -> None:
        if not COINBASE_SCRIPT_MIN_SIZE <= len(self.coinbase) <= COINBASE_SCRIPT_MAX_SIZE:
            raise ValueError(
                f"coinbase script must be {COINBASE_SCRIPT_MIN_SIZE}-{COINBASE_SCRIPT_MAX_SIZE}"
                f" bytes, got {len(self.coinbase)}"
            )
        _check_range("sequence", self.sequence, UINT32)

    @property
    def script_bytes(self) -> int:
        """Length of ``coinbase``, serialized as a compactSize before it."""
        return len(self.coinbase)

    def serialize(self) -> bytes:
        """The input without its witness, which the transaction serializes."""
        return (
            self.previous_output.serialize()
            + encode_varint(self.script_bytes)
            + self.coinbase
            + int_to_little_endian(self.sequence, 4)
        )

    def __repr__(self) -> str:
        return (
            f"CoinbaseInput(coinbase={self.coinbase.hex()!r},"
            f" sequence={self.sequence:#010x}{_witness_repr(self.witness)})"
        )


@dataclass(frozen=True, slots=True)
class TxOut:
    value: int
    script_pubkey: Script

    def __post_init__(self) -> None:
        _check_range("value", self.value, INT64)

    @property
    def script_bytes(self) -> int:
        """Length of ``script_pubkey`` (pk_script bytes), serialized as a compactSize before it."""
        return len(self.script_pubkey.raw)

    def serialize(self) -> bytes:
        return (
            self.value.to_bytes(8, "little", signed=True)  # int64_t
            + encode_varint(self.script_bytes)
            + self.script_pubkey.raw
        )

    def __repr__(self) -> str:
        return f"TxOut(value={self.value}, script_pubkey={self.script_pubkey.raw.hex()!r})"


@dataclass(frozen=True, slots=True)
class Transaction:
    version: int
    inputs: tuple[TxIn | CoinbaseInput, ...]
    outputs: tuple[TxOut, ...]
    locktime: int

    def __post_init__(self) -> None:
        _check_range("version", self.version, INT32)
        _check_range("locktime", self.locktime, UINT32)
        if len(self.inputs) > 1 and any(isinstance(i, CoinbaseInput) for i in self.inputs):
            raise ValueError("a coinbase transaction has exactly one input")

    def serialized_legacy(self) -> bytes:
        """The transaction without witness data, the bytes the txid is hashed from."""
        return self._serialize(with_witness=False)

    def serialized_segwit(self) -> bytes:
        """The transaction with its witness data (BIP 144), the bytes the wtxid is hashed from."""
        if not self.has_witness:
            raise ValueError("no input has witness data: use serialized_legacy")
        return self._serialize(with_witness=True)

    def serialized(self) -> bytes:
        """The transaction as it is sent and stored: SegWit format only if it has witnesses."""
        return self._serialize(with_witness=self.has_witness)

    def _serialize(self, with_witness: bool) -> bytes:
        parts = [self.version.to_bytes(4, "little", signed=True)]  # int32_t
        if with_witness:
            parts.append(bytes([SEGWIT_MARKER, SEGWIT_FLAG]))
        parts.append(encode_varint(self.tx_in_count))
        parts += (tx_in.serialize() for tx_in in self.inputs)
        parts.append(encode_varint(self.tx_out_count))
        parts += (tx_out.serialize() for tx_out in self.outputs)
        if with_witness:  # one witness per input, after all the outputs
            parts += (_serialize_witness(tx_in.witness) for tx_in in self.inputs)
        parts.append(int_to_little_endian(self.locktime, 4))
        return b"".join(parts)

    def hash(self) -> bytes:
        return double_sha256(self.serialized_legacy())[::-1]

    def fee(self, input_values: Sequence[int]) -> int:
        """Total input value minus total output value, in satoshis."""
        if self.is_coinbase:
            raise ValueError("a coinbase transaction spends no outputs, so it has no fee")
        if len(input_values) != self.tx_in_count:
            raise ValueError(f"expected {self.tx_in_count} input values, got {len(input_values)}")
        return sum(input_values) - sum(tx_out.value for tx_out in self.outputs)

    def id(self) -> str:
        return self.hash().hex()

    def verify(self, prev_outputs: Sequence[TxOut]) -> bool:
        """True if the transaction spends no more than its inputs hold and every input is valid."""
        if self.is_coinbase:
            raise ValueError("a coinbase transaction is checked as part of its block")
        if len(prev_outputs) != self.tx_in_count:
            raise ValueError(
                f"expected {self.tx_in_count} previous outputs, got {len(prev_outputs)}"
            )
        if self.fee([prev_output.value for prev_output in prev_outputs]) < 0:
            return False  # creates money out of nothing
        return all(self.verify_input(i, prev_output) for i, prev_output in enumerate(prev_outputs))

    def verify_input(self, index: int, prev_output: TxOut) -> bool:
        """True if ``inputs[index]`` satisfies the script of ``prev_output``, the output it spends.

        The index matters: what a signature signs (the signature hash) depends on it.
        """
        raise NotImplementedError("needs script evaluation and signature hashes")

    @property
    def tx_in_count(self) -> int:
        return len(self.inputs)

    @property
    def tx_out_count(self) -> int:
        return len(self.outputs)

    @property
    def has_witness(self) -> bool:
        """True if any input has witness data, so the SegWit format must be used."""
        return any(tx_in.witness for tx_in in self.inputs)

    @property
    def is_coinbase(self) -> bool:
        return self.tx_in_count == 1 and isinstance(self.inputs[0], CoinbaseInput)

    def __repr__(self) -> str:
        return "\n".join(
            [
                f"Transaction(\ntxid={self.id()}, version={self.version}, locktime={self.locktime},",
                "\tinputs=[",
                *(f"\t\t{tx_in!r}," for tx_in in self.inputs),
                "  ],",
                "\toutputs=[",
                *(f"\t\t{tx_out!r}," for tx_out in self.outputs),
                "  ],",
                ")",
            ]
        )
