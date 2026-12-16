"""Transaction data model: outpoints, inputs, outputs and transactions.

The classes are immutable, laid out as in the serialized format, and serialize back
to the exact bytes they were parsed from.

Typical usage example:

    tx = parse_transaction(raw_hex)
    tx.id(), tx.wtxid(), tx.vsize()
    tx.fee(input_values)
    tx.serialized().hex() == raw_hex
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import ClassVar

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
    WITNESS_SCALE_FACTOR,
)
from btc.utils.constants import INT32_RANGE, INT64_RANGE, UINT32_RANGE
from btc.utils.encoding import encode_varint, int_to_little_endian
from btc.utils.log import get_logger, log_error

__all__ = ["CoinbaseInput", "Outpoint", "Transaction", "TxIn", "TxOut"]

TXID_SIZE = 32

log = get_logger("tx")


def _witness_repr(witness: tuple[bytes, ...]) -> str:
    if not witness:
        return ""
    return ", witness=[" + ", ".join(repr(item.hex()) for item in witness) + "]"


def _serialize_witness(witness: tuple[bytes, ...]) -> bytes:
    return encode_varint(len(witness)) + b"".join(encode_varint(len(i)) + i for i in witness)


def _check_range(name: str, value: int, bounds: tuple[int, int]) -> None:
    lo, hi = bounds
    if not lo <= value <= hi:
        raise log_error(log, ValueError(f"{name} must be in [{lo}, {hi}], got {value}"))


@dataclass(frozen=True, slots=True)
class Outpoint:
    """A reference to one output of an earlier transaction.

    Attributes:
        txid: That transaction's id, 32 bytes in internal (reversed) byte order.
        index: The output's position in that transaction.
    """

    txid: bytes  # char[32]
    index: int  # uint32_t

    def __post_init__(self) -> None:
        if len(self.txid) != TXID_SIZE:
            raise log_error(
                log, ValueError(f"txid must be {TXID_SIZE} bytes, got {len(self.txid)}")
            )
        _check_range("index", self.index, UINT32_RANGE)

    @property
    def is_null(self) -> bool:  # a coinbase input's outpoint
        return self.txid == NULL_OUTPOINT_TXID and self.index == NULL_OUTPOINT_INDEX

    def serialize(self) -> bytes:
        return self.txid + int_to_little_endian(self.index, 4)

    def __repr__(self) -> str:
        return f"Outpoint(txid={self.txid[::-1].hex()}, index={self.index})"

    def __str__(self) -> str:
        return f"{self.txid[::-1].hex()}:{self.index}"


NULL_OUTPOINT = Outpoint(NULL_OUTPOINT_TXID, NULL_OUTPOINT_INDEX)


@dataclass(frozen=True, slots=True)
class TxIn:
    """An input spending an earlier output.

    Attributes:
        previous_output: The output it spends.
        script_sig: The unlocking script.
        sequence: Sequence number; relative locktimes (BIP 68) and RBF use it.
        witness: Witness stack, empty for a legacy input; the transaction serializes it.
    """

    previous_output: Outpoint
    script_sig: Script
    sequence: int = SEQUENCE_FINAL  # uint32_t
    witness: tuple[bytes, ...] = ()

    def __post_init__(self) -> None:
        if self.previous_output.is_null:
            raise log_error(log, ValueError("an input with the null outpoint is a CoinbaseInput"))
        _check_range("sequence", self.sequence, UINT32_RANGE)

    @property
    def script_bytes(self) -> int:
        return len(self.script_sig.raw)

    def serialize(self) -> bytes:
        """Serialize the input without its witness."""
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
    """The only input of a coinbase transaction, the one that creates the block reward.

    Attributes:
        previous_output: Always the null outpoint (a class attribute).
        coinbase: The miner's data, 2-100 bytes; starts with the block height (BIP 34).
        sequence: Sequence number.
        witness: In a SegWit block, one 32-byte item: the witness reserved value.
    """

    previous_output: ClassVar[Outpoint] = NULL_OUTPOINT

    coinbase: bytes
    sequence: int = SEQUENCE_FINAL  # uint32_t
    witness: tuple[bytes, ...] = ()

    def __post_init__(self) -> None:
        if not COINBASE_SCRIPT_MIN_SIZE <= len(self.coinbase) <= COINBASE_SCRIPT_MAX_SIZE:
            size, lo, hi = len(self.coinbase), COINBASE_SCRIPT_MIN_SIZE, COINBASE_SCRIPT_MAX_SIZE
            raise log_error(log, ValueError(f"coinbase script must be {lo}-{hi} bytes, got {size}"))
        _check_range("sequence", self.sequence, UINT32_RANGE)

    @property
    def script_bytes(self) -> int:
        return len(self.coinbase)

    def serialize(self) -> bytes:
        """Serialize the input without its witness."""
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
    """An output: an amount locked by a script.

    Attributes:
        value: The amount, in satoshis.
        script_pubkey: The locking script.
    """

    value: int
    script_pubkey: Script

    def __post_init__(self) -> None:
        _check_range("value", self.value, INT64_RANGE)

    @property
    def script_bytes(self) -> int:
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
    """A Bitcoin transaction, legacy or SegWit.

    Attributes:
        version: Transaction version, a signed 32-bit int.
        inputs: The inputs; a coinbase transaction has exactly one, a CoinbaseInput.
        outputs: The outputs.
        locktime: Earliest block height or time the transaction can be mined at.
    """

    version: int
    inputs: tuple[TxIn | CoinbaseInput, ...]
    outputs: tuple[TxOut, ...]
    locktime: int

    def __post_init__(self) -> None:
        _check_range("version", self.version, INT32_RANGE)
        _check_range("locktime", self.locktime, UINT32_RANGE)
        if len(self.inputs) > 1 and any(isinstance(i, CoinbaseInput) for i in self.inputs):
            raise log_error(log, ValueError("a coinbase transaction has exactly one input"))

    def serialized_legacy(self) -> bytes:
        return self._serialize(with_witness=False)

    def serialized_segwit(self) -> bytes:
        """Serialize with witness data (BIP 144); raises if no input has any."""
        if not self.has_witness:
            raise log_error(log, ValueError("no input has witness data: use serialized_legacy"))
        return self._serialize(with_witness=True)

    def serialized(self) -> bytes:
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
        # The txid, display order. Witnesses are left out, so they can't change it.
        return double_sha256(self.serialized_legacy())[::-1]

    def id(self) -> str:
        return self.hash().hex()

    def witness_hash(self) -> bytes:
        # The wtxid, display order; equals the txid when there are no witnesses.
        return double_sha256(self.serialized())[::-1]

    def wtxid(self) -> str:
        return self.witness_hash().hex()

    def size(self) -> int:
        return len(self.serialized())

    def weight(self) -> int:
        """BIP 141 weight: non-witness bytes count 4 times, witness bytes once."""
        base_size = len(self.serialized_legacy())
        return base_size * (WITNESS_SCALE_FACTOR - 1) + self.size()

    def vsize(self) -> int:
        return -(-self.weight() // WITNESS_SCALE_FACTOR)  # weight / 4, rounded up

    def fee(self, input_values: Sequence[int]) -> int:
        """Return total input value minus total output value, in satoshis.

        Args:
            input_values: The value of the output each input spends, in input order.
        """
        if self.is_coinbase:
            raise log_error(log, ValueError("a coinbase transaction spends no outputs: no fee"))
        if len(input_values) != self.tx_in_count:
            expected, got = self.tx_in_count, len(input_values)
            raise log_error(log, ValueError(f"expected {expected} input values, got {got}"))
        return sum(input_values) - sum(tx_out.value for tx_out in self.outputs)

    def verify(self, prev_outputs: Sequence[TxOut]) -> bool:
        """Check the fee isn't negative and every input unlocks the output it spends.

        Args:
            prev_outputs: The output each input spends, in input order.
        """
        if self.is_coinbase:
            raise log_error(log, ValueError("a coinbase transaction is checked with its block"))
        if len(prev_outputs) != self.tx_in_count:
            expected, got = self.tx_in_count, len(prev_outputs)
            raise log_error(log, ValueError(f"expected {expected} previous outputs, got {got}"))
        fee = self.fee([prev_output.value for prev_output in prev_outputs])
        if fee < 0:  # creates money out of nothing
            log.debug("tx %s spends %d sat more than its inputs hold", self.id(), -fee)
            return False
        return all(self.verify_input(i, prev_output) for i, prev_output in enumerate(prev_outputs))

    def verify_input(self, index: int, prev_output: TxOut) -> bool:
        """Check that inputs[index] unlocks prev_output's script.

        Args:
            index: The input's position; the signature hash depends on it.
            prev_output: The output that input spends.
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
        return any(tx_in.witness for tx_in in self.inputs)

    @property
    def is_coinbase(self) -> bool:
        return self.tx_in_count == 1 and isinstance(self.inputs[0], CoinbaseInput)

    def __repr__(self) -> str:
        indent = " " * 4
        return "\n".join(
            [
                "Transaction(",
                f"{indent}txid={self.id()},",
                f"{indent}version={self.version}, locktime={self.locktime},",
                f"{indent}inputs=[",
                *(f"{indent * 2}{tx_in!r}," for tx_in in self.inputs),
                f"{indent}],",
                f"{indent}outputs=[",
                *(f"{indent * 2}{tx_out!r}," for tx_out in self.outputs),
                f"{indent}],",
                ")",
            ]
        )
