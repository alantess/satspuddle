"""Transaction data model, laid out as in the serialized format."""

from dataclasses import dataclass
from io import BytesIO
from typing import BinaryIO, ClassVar

from btc.hash.hashes import double_sha256
from btc.tx.constants import (
    COINBASE_SCRIPT_MAX_SIZE,
    COINBASE_SCRIPT_MIN_SIZE,
    NULL_OUTPOINT_INDEX,
    NULL_OUTPOINT_TXID,
    SEQUENCE_FINAL,
)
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


NULL_OUTPOINT = Outpoint(NULL_OUTPOINT_TXID, NULL_OUTPOINT_INDEX)


@dataclass(frozen=True, slots=True)
class TxIn:
    """An input spending an earlier output.

    ``witness`` is the input's witness stack (Bitcoin Core's ``CTxIn::scriptWitness``):
    empty for a legacy input. Like in Core, it is not serialized with the input but by
    the transaction, after all the outputs.
    """

    previous_output: Outpoint
    script_sig: bytes
    sequence: int = SEQUENCE_FINAL  # uint32_t
    witness: tuple[bytes, ...] = ()

    def __post_init__(self) -> None:
        if self.previous_output.is_null:
            raise ValueError("an input with the null outpoint is a CoinbaseInput")
        _check_range("sequence", self.sequence, UINT32)

    @property
    def script_bytes(self) -> int:
        """Length of ``script_sig``, serialized as a compactSize before it."""
        return len(self.script_sig)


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


@dataclass(frozen=True, slots=True)
class TxOut:
    value: int
    script_pubkey: bytes

    def __post_init__(self) -> None:
        _check_range("value", self.value, INT64)

    @property
    def script_bytes(self) -> int:
        """Length of ``script_pubkey`` (pk_script bytes), serialized as a compactSize before it."""
        return len(self.script_pubkey)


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

    def serialized_legacy(self):
        pass

    def hash(self):
        return double_sha256(self.serialized_legacy())[::-1]

    def id(self):
        return self.hash().hex()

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
        tx_ins, tx_outs = ""
        for tx_in in self.inputs:
            tx_ins += tx_in.__repr__() + "\n"
        for tx_out in self.outputs:
            tx_outs += tx_out.__repr__() + "\n"
        return f"Transaction({self.id()} {self.version=} inputs={tx_ins} outputs={tx_outs} {self.locktime=})"
