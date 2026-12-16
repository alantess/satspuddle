"""Bitcoin Script: scripts, script numbers and script errors, as in Bitcoin Core.

A Script keeps its exact bytes and reads instructions from them on demand, so
re-serializing never changes a txid. See README.md and TODO.md in this directory.

Typical usage example:

    lock = Script.p2pkh(pubkey_hash)
    for opcode, data in lock.ops():
        ...
    lock.to_asm()  # "OP_DUP OP_HASH160 <hash> OP_EQUALVERIFY OP_CHECKSIG"
    ScriptNum.from_bytes(item, required_minimal=True) + 1
"""

from collections.abc import Buffer, Iterator
from dataclasses import dataclass
from typing import Self

from btc.hash.hashes import hash160
from btc.script.constants import (
    DEFAULT_MAX_BYTES,
    MAGNITUDE_MASK,
    MAX_OPCODE,
    MAX_PUBKEYS_PER_MULTISIG,
    MAX_SCRIPT_ELEMENT_SIZE,
    MAX_SCRIPT_SIZE,
    SIGN_BIT,
    OpCode,
)
from btc.utils.constants import INT32_MAX, INT32_MIN, INT64_MAX, INT64_MIN, UINT32_MAX
from btc.utils.encoding import int_to_little_endian, little_endian_to_int
from btc.utils.log import get_logger, log_error

__all__ = ["Script", "ScriptError", "ScriptNum", "get_op_name", "get_script_op"]

log = get_logger("script")

# Bytes after OP_PUSHDATA1, 2 and 4 that hold the push size.
_PUSHDATA_SIZE_BYTES = {OpCode.OP_PUSHDATA1: 1, OpCode.OP_PUSHDATA2: 2, OpCode.OP_PUSHDATA4: 4}


def get_op_name(opcode: int) -> str:
    """Return the opcode's name as Core's GetOpName prints it in disassembly."""
    if opcode == OpCode.OP_0:
        return "0"
    if opcode == OpCode.OP_1NEGATE:
        return "-1"
    if OpCode.OP_1 <= opcode <= OpCode.OP_16:
        return str(Script.decode_op_n(opcode))
    try:
        return OpCode(opcode).name  # aliases resolve to Core's names, e.g. 0xb1 -> CLTV
    except ValueError:
        return "OP_UNKNOWN"


def get_script_op(script: bytes, pc: int) -> tuple[int, bytes, int] | None:
    """Read the instruction at pc as (opcode, data, next_pc), like Core's GetScriptOp.

    Args:
        script: The script's bytes.
        pc: The instruction's offset. Returns None there if the script ends or a push
            runs past its end.
    """
    if pc >= len(script):
        return None
    opcode = script[pc]
    pc += 1
    if opcode > OpCode.OP_PUSHDATA4:
        return opcode, b"", pc

    if opcode < OpCode.OP_PUSHDATA1:
        size = opcode  # direct push: the opcode is the size
    else:
        width = _PUSHDATA_SIZE_BYTES[OpCode(opcode)]
        if len(script) - pc < width:
            return None
        size = little_endian_to_int(script[pc : pc + width])
        pc += width
    if len(script) - pc < size:
        return None
    return opcode, script[pc : pc + size], pc + size


class ScriptError(Exception):
    """A script failed to parse or run."""


@dataclass(frozen=True, slots=True)
class Script:
    """A script, such as an input's script_sig or an output's script_pubkey.

    Attributes:
        raw: The script's exact bytes, never re-encoded (that could change the txid).
    """

    raw: bytes = b""

    def __post_init__(self) -> None:
        if isinstance(self.raw, (bytearray, memoryview)):
            object.__setattr__(self, "raw", bytes(self.raw))  # frozen: bypass __setattr__
        elif not isinstance(self.raw, bytes):
            raise log_error(log, TypeError(f"script must be bytes, got {type(self.raw).__name__}"))

    def _append_data_size(self, size: int) -> Self:
        """Append the shortest push prefix for size bytes: direct, or OP_PUSHDATA1/2/4."""
        if not 0 <= size <= UINT32_MAX:
            raise log_error(log, ValueError(f"push size must be in [0, {UINT32_MAX}], got {size}"))
        if size < OpCode.OP_PUSHDATA1:
            prefix = bytes([size])
        elif size <= 0xFF:
            prefix = bytes([OpCode.OP_PUSHDATA1, size])
        elif size <= 0xFFFF:
            prefix = bytes([OpCode.OP_PUSHDATA2]) + int_to_little_endian(size, 2)
        else:
            prefix = bytes([OpCode.OP_PUSHDATA4]) + int_to_little_endian(size, 4)
        return type(self)(self.raw + prefix)

    def _append_data(self, data: Buffer) -> Self:
        return type(self)(self.raw + bytes(data))

    def push_int(self, n: int) -> Self:
        """Append a push of n, like Core's push_int64: OP_N for -1 to 16, else ScriptNum bytes."""
        if n == -1 or 1 <= n <= 16:
            return type(self)(self.raw + bytes([n + (OpCode.OP_1 - 1)]))
        if n == 0:
            return type(self)(self.raw + bytes([OpCode.OP_0]))
        encoded = ScriptNum(n).to_bytes()
        return self.push_data(encoded)

    def push_opcode(self, opcode: int) -> Self:
        """Append a bare opcode; push opcodes 0x01-0x4e need push_data instead."""
        if not 0 <= opcode <= 0xFF:
            raise log_error(log, ValueError(f"opcode must be one byte, got {opcode}"))
        if 0 < opcode <= OpCode.OP_PUSHDATA4:
            raise log_error(log, ValueError(f"{opcode:#04x} pushes data: use push_data"))
        return type(self)(self.raw + bytes([opcode]))

    def push_data(self, data: Buffer) -> Self:
        """Append a push of data: its shortest size prefix, then the bytes as is."""
        data = bytes(data)
        return self._append_data_size(len(data))._append_data(data)

    @classmethod
    def p2sh(cls, redeem_script: Script) -> Self:
        return (
            cls()
            .push_opcode(OpCode.OP_HASH160)
            .push_data(hash160(redeem_script.raw))
            .push_opcode(OpCode.OP_EQUAL)
        )

    @classmethod
    def p2pkh(cls, pubkey_hash: bytes) -> Self:
        """Build OP_DUP OP_HASH160 <pubkey_hash> OP_EQUALVERIFY OP_CHECKSIG.

        Args:
            pubkey_hash: hash160 of the public key, 20 bytes.
        """
        if len(pubkey_hash) != 20:
            raise log_error(
                log, ValueError(f"pubkey hash must be 20 bytes, got {len(pubkey_hash)}")
            )
        return (
            cls()
            .push_opcode(OpCode.OP_DUP)
            .push_opcode(OpCode.OP_HASH160)
            .push_data(pubkey_hash)
            .push_opcode(OpCode.OP_EQUALVERIFY)
            .push_opcode(OpCode.OP_CHECKSIG)
        )

    @property
    def is_p2sh(self) -> bool:  # OP_HASH160 <20 bytes> OP_EQUAL (BIP 16)
        raw = self.raw
        return (
            len(raw) == 23
            and raw[0] == OpCode.OP_HASH160
            and raw[1] == 20  # direct push of the 20-byte script hash
            and raw[22] == OpCode.OP_EQUAL
        )

    @property
    def is_p2pkh(self) -> bool:  # OP_DUP OP_HASH160 <20 bytes> OP_EQUALVERIFY OP_CHECKSIG
        raw = self.raw
        return (
            len(raw) == 25
            and raw[0] == OpCode.OP_DUP
            and raw[1] == OpCode.OP_HASH160
            and raw[2] == 20  # direct push of the 20-byte pubkey hash
            and raw[23] == OpCode.OP_EQUALVERIFY
            and raw[24] == OpCode.OP_CHECKSIG
        )

    def get_op(self, pc: int) -> tuple[int, bytes, int] | None:
        return get_script_op(self.raw, pc)

    def ops(self) -> Iterator[tuple[int, bytes]]:
        """Yield (opcode, data) per instruction; raise ScriptError at a truncated push."""
        pc = 0
        while pc < len(self.raw):
            op = self.get_op(pc)
            if op is None:
                # A script failure, not a bug: the interpreter and sigop counters expect these.
                log.debug("bad opcode at byte %d of %d: push runs past the end", pc, len(self.raw))
                raise ScriptError(f"bad opcode: push at byte {pc} runs past the end of the script")
            opcode, data, pc = op
            yield opcode, data

    def get_sig_op_count(self, script_sig: Script) -> int:
        """Count the sigops this script_pubkey costs when script_sig spends it.

        Args:
            script_sig: The spending script; for P2SH, its last push (the redeem script) is
                what gets counted.
        """
        if not self.is_p2sh:
            return self._count_sig_ops(accurate=True)

        data = b""
        try:
            for opcode, data in script_sig.ops():
                if opcode > OpCode.OP_16:
                    log.debug("P2SH script_sig isn't push-only (%s): 0 sigops", get_op_name(opcode))
                    return 0
        except ScriptError:
            log.debug("P2SH script_sig is unreadable: 0 sigops")
            return 0
        count = Script(data)._count_sig_ops(accurate=True)  # data: the last push
        log.debug("P2SH redeem script (%d bytes): %d sigops", len(data), count)
        return count

    def _count_sig_ops(self, accurate: bool) -> int:
        """Count signature operations, like Core's GetSigOpCount(fAccurate).

        Args:
            accurate: Count a multisig by the OP_N key count before it, not the maximum 20.
        """
        count, last_opcode = 0, OpCode.OP_INVALIDOPCODE
        try:
            for opcode, _ in self.ops():
                if opcode in (OpCode.OP_CHECKSIG, OpCode.OP_CHECKSIGVERIFY):
                    count += 1
                elif opcode in (OpCode.OP_CHECKMULTISIG, OpCode.OP_CHECKMULTISIGVERIFY):
                    if accurate and OpCode.OP_1 <= last_opcode <= OpCode.OP_16:
                        count += self.decode_op_n(last_opcode)
                    else:
                        count += MAX_PUBKEYS_PER_MULTISIG
                last_opcode = opcode
        except ScriptError:
            log.debug("sigop count stopped at an unreadable push: %d so far", count)  # as Core
        return count

    @staticmethod
    def decode_op_n(opcode: int) -> int:
        """Return the number OP_0 or OP_1-OP_16 pushes."""
        if opcode == OpCode.OP_0:
            return 0
        if not OpCode.OP_1 <= opcode <= OpCode.OP_16:
            raise log_error(log, ValueError(f"not OP_0 or OP_1-OP_16: {opcode:#04x}"))
        return opcode - (OpCode.OP_1 - 1)

    @staticmethod
    def encode_op_n(n: int) -> OpCode:
        """Return the opcode that pushes n, for 0 to 16."""
        if not 0 <= n <= 16:
            raise log_error(log, ValueError(f"OP_N only encodes 0-16, got {n}"))
        if n == 0:
            return OpCode.OP_0
        return OpCode(OpCode.OP_1 + n - 1)

    @property
    def has_valid_ops(self) -> bool:
        """True if every op reads cleanly, is at most MAX_OPCODE and pushes at most 520 bytes."""
        try:
            for opcode, data in self.ops():
                if opcode > MAX_OPCODE:
                    log.debug("invalid op: %s is above MAX_OPCODE", get_op_name(opcode))
                    return False
                if len(data) > MAX_SCRIPT_ELEMENT_SIZE:
                    log.debug(
                        "invalid op: %d-byte push exceeds %d", len(data), MAX_SCRIPT_ELEMENT_SIZE
                    )
                    return False
        except ScriptError:
            return False
        return True

    @property
    def is_unspendable(self) -> bool:
        """True if it starts with OP_RETURN or exceeds MAX_SCRIPT_SIZE: nothing can spend it."""
        starts_with_return = self.raw[:1] == bytes([OpCode.OP_RETURN])
        return starts_with_return or len(self.raw) > MAX_SCRIPT_SIZE

    def clear(self) -> Self:  # immutable: returns an empty script
        return type(self)()

    def to_asm(self) -> str:
        """Disassemble like Core's ScriptToAsmStr, the format of the node's asm field."""
        parts = []
        try:
            for opcode, data in self.ops():
                if opcode > OpCode.OP_PUSHDATA4:
                    parts.append(get_op_name(opcode))
                elif len(data) <= DEFAULT_MAX_BYTES:
                    parts.append(str(ScriptNum.from_bytes(data, required_minimal=False).clamp()))
                else:
                    parts.append(data.hex())
        except ScriptError:
            parts.append("[error]")
        return " ".join(parts)

    def __repr__(self) -> str:
        return f"Script({self.to_asm()})"


@dataclass(frozen=True, slots=True, eq=False)
class ScriptNum:
    """A number on the script stack, like Core's CScriptNum.

    Little-endian with a sign bit; stack operands are at most 4 bytes, results can be
    longer. Compares and does +, -, unary - and & with a ScriptNum or an int.

    Attributes:
        value: The number, within int64.
    """

    value: int

    def __post_init__(self) -> None:
        if not INT64_MIN <= self.value <= INT64_MAX:
            raise log_error(log, OverflowError(f"{self.value} does not fit the signed 64-bit int"))

    @staticmethod
    def _is_minimal(encoded: bytes) -> bool:
        """True unless padded with a zero byte or encoding negative zero."""
        if not encoded:
            return True
        if encoded[-1] & MAGNITUDE_MASK:
            return True
        return len(encoded) > 1 and bool(encoded[-2] & SIGN_BIT)

    @staticmethod
    def _decode(encoded: bytes) -> int:
        if not encoded:
            return 0
        is_negative = bool(encoded[-1] & SIGN_BIT)
        magnitude_bytes = encoded[:-1] + bytes([encoded[-1] & MAGNITUDE_MASK])
        magnitude = int.from_bytes(magnitude_bytes, "little")
        return -magnitude if is_negative else magnitude

    def to_bytes(self) -> bytes:
        """Encode in the shortest form: empty for zero, an extra byte only if the sign needs one."""
        if self.value == 0:
            return b""
        magnitude = abs(self.value)
        byte_count = magnitude.bit_length() // 8 + 1  # leaves the top bit free for the sign
        encoded = bytearray(magnitude.to_bytes(byte_count, "little"))
        if self.value < 0:
            encoded[-1] |= SIGN_BIT
        return bytes(encoded)

    @classmethod
    def from_bytes(
        cls, encoded: bytes, required_minimal: bool, max_bytes: int = DEFAULT_MAX_BYTES
    ) -> Self:
        """Decode a stack item.

        Args:
            encoded: The item's bytes.
            required_minimal: Reject non-minimal encodings (the MINIMALDATA rule).
            max_bytes: The longest allowed encoding: 4 for arithmetic, 5 for CLTV/CSV.
        """
        if len(encoded) > max_bytes:
            log.debug("script number overflow: %d bytes, max %d", len(encoded), max_bytes)
            raise ScriptError("script number overflow")
        if required_minimal and not cls._is_minimal(encoded):
            log.debug("non-minimally encoded script number: %s", encoded.hex())
            raise ScriptError("non-minimally encoded script number")
        return cls(cls._decode(encoded))

    def clamp(self) -> int:  # Core's getint(): clamped to int32
        return max(INT32_MIN, min(self.value, INT32_MAX))

    def __int__(self) -> int:
        return self.value

    def __bool__(self) -> bool:
        return self.value != 0

    def __repr__(self) -> str:
        return f"ScriptNum({self.value})"

    # --- operators -----------------------------------------------------------------
    # Each returns NotImplemented for other types, so Python raises TypeError.

    def __eq__(self, other: object) -> bool:
        rhs = _operand(other)
        return NotImplemented if rhs is None else self.value == rhs

    def __hash__(self) -> int:
        return hash(self.value)  # equal to the int it equals

    def __lt__(self, other: ScriptNum | int) -> bool:
        rhs = _operand(other)
        return NotImplemented if rhs is None else self.value < rhs

    def __le__(self, other: ScriptNum | int) -> bool:
        rhs = _operand(other)
        return NotImplemented if rhs is None else self.value <= rhs

    def __gt__(self, other: ScriptNum | int) -> bool:
        rhs = _operand(other)
        return NotImplemented if rhs is None else self.value > rhs

    def __ge__(self, other: ScriptNum | int) -> bool:
        rhs = _operand(other)
        return NotImplemented if rhs is None else self.value >= rhs

    def __add__(self, other: ScriptNum | int) -> ScriptNum:
        rhs = _operand(other)
        return NotImplemented if rhs is None else ScriptNum(self.value + rhs)

    __radd__ = __add__

    def __sub__(self, other: ScriptNum | int) -> ScriptNum:
        rhs = _operand(other)
        return NotImplemented if rhs is None else ScriptNum(self.value - rhs)

    def __rsub__(self, other: int) -> ScriptNum:
        lhs = _operand(other)
        return NotImplemented if lhs is None else ScriptNum(lhs - self.value)

    def __and__(self, other: ScriptNum | int) -> ScriptNum:
        rhs = _operand(other)
        return NotImplemented if rhs is None else ScriptNum(self.value & rhs)

    __rand__ = __and__

    def __neg__(self) -> ScriptNum:
        return ScriptNum(-self.value)


def _operand(other: object) -> int | None:
    """Return the int value of a ScriptNum or int operand; None for other types."""
    if isinstance(other, ScriptNum):
        return other.value
    if isinstance(other, int):
        return other
    return None
