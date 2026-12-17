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

from collections.abc import Buffer, Iterator, Sequence
from dataclasses import dataclass
from typing import BinaryIO, Self

from btc.ecc.constants import SEC_COMPRESSED_SIZE, SEC_UNCOMPRESSED_SIZE
from btc.hash.hashes import hash160, sha256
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
from btc.script.errors import ScriptError, ScriptErrorCode
from btc.utils.constants import (
    HASH160_SIZE,
    HASH_SIZE,
    INT32_MAX,
    INT32_MIN,
    INT64_MAX,
    INT64_MIN,
    UINT32_RANGE,
)
from btc.utils.encoding import (
    encode_varint,
    int_to_little_endian,
    little_endian_to_int,
    read_varint,
)
from btc.utils.helpers import check_range, check_size, read_exact
from btc.utils.log import get_logger, log_error

__all__ = ["Script", "ScriptNum", "ScriptWitness", "get_op_name", "get_script_op"]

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
        check_range("push size", size, UINT32_RANGE)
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

    @classmethod
    def parse(cls, stream: BinaryIO) -> Self:
        return cls(read_exact(stream, read_varint(stream), "script"))

    def serialize(self) -> bytes:
        return encode_varint(len(self.raw)) + self.raw

    @property
    def is_push_only(self) -> bool:
        """True if every op only pushes, like Core's IsPushOnly (OP_RESERVED counts as one)."""
        try:
            return all(op <= OpCode.OP_16 for op, _ in self.ops())
        except ScriptError:
            return False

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
        check_size("pubkey hash", pubkey_hash, HASH160_SIZE)
        return (
            cls()
            .push_opcode(OpCode.OP_DUP)
            .push_opcode(OpCode.OP_HASH160)
            .push_data(pubkey_hash)
            .push_opcode(OpCode.OP_EQUALVERIFY)
            .push_opcode(OpCode.OP_CHECKSIG)
        )

    @classmethod
    def p2ms(cls, required: int, pubkeys: Sequence[bytes]) -> Self:
        """Build <required> <pubkey>... <n> OP_CHECKMULTISIG, like Core's GetScriptForMultisig.

        Args:
            required: Signatures needed to spend, 1 to len(pubkeys).
            pubkeys: SEC-encoded public keys (33 or 65 bytes), at most 20.
        """
        if not 1 <= len(pubkeys) <= MAX_PUBKEYS_PER_MULTISIG:
            raise log_error(
                log,
                ValueError(f"multisig takes 1-{MAX_PUBKEYS_PER_MULTISIG} keys, got {len(pubkeys)}"),
            )
        if not 1 <= required <= len(pubkeys):
            raise log_error(
                log, ValueError(f"required must be 1-{len(pubkeys)} signatures, got {required}")
            )
        script = cls().push_int(required)
        for pubkey in pubkeys:
            if len(pubkey) not in (SEC_COMPRESSED_SIZE, SEC_UNCOMPRESSED_SIZE):
                raise log_error(
                    log, ValueError(f"pubkey must be 33 or 65 bytes, got {len(pubkey)}")
                )
            script = script.push_data(pubkey)  # immutable: keep each new script
        return script.push_int(len(pubkeys)).push_opcode(OpCode.OP_CHECKMULTISIG)

    @classmethod
    def p2wpkh(cls, pubkey_hash: bytes) -> Self:
        """Build OP_0 <pubkey_hash>: SegWit v0 pay-to-pubkey-hash (BIP 141).

        Args:
            pubkey_hash: hash160 of the compressed public key, 20 bytes.
        """
        check_size("pubkey hash", pubkey_hash, HASH160_SIZE)
        return cls().push_opcode(OpCode.OP_0).push_data(pubkey_hash)

    @classmethod
    def p2wsh(cls, witness_script: Script) -> Self:
        """Build OP_0 <sha256(witness_script)>: SegWit v0 pay-to-script-hash (BIP 141).

        Unlike P2SH, the hash is a single SHA-256, 32 bytes.
        """
        return cls().push_opcode(OpCode.OP_0).push_data(sha256(witness_script.raw))

    @classmethod
    def p2tr(cls, output_key: bytes) -> Self:
        """Build OP_1 <output_key>: pay-to-taproot (BIP 341).

        Args:
            output_key: The 32-byte x-only output key: the internal key already tweaked
                with the script tree's root (BIP 341's taproot_output_script).
        """
        check_size("taproot output key", output_key, 32)
        return cls().push_opcode(OpCode.OP_1).push_data(output_key)

    @property
    def is_p2sh(self) -> bool:  # OP_HASH160 <20 bytes> OP_EQUAL (BIP 16)
        raw = self.raw
        return (
            len(raw) == 23
            and raw[0] == OpCode.OP_HASH160
            and raw[1] == HASH160_SIZE  # direct push of the 20-byte script hash
            and raw[22] == OpCode.OP_EQUAL
        )

    @property
    def is_p2pkh(self) -> bool:  # OP_DUP OP_HASH160 <20 bytes> OP_EQUALVERIFY OP_CHECKSIG
        raw = self.raw
        return (
            len(raw) == 25
            and raw[0] == OpCode.OP_DUP
            and raw[1] == OpCode.OP_HASH160
            and raw[2] == HASH160_SIZE  # direct push of the 20-byte pubkey hash
            and raw[23] == OpCode.OP_EQUALVERIFY
            and raw[24] == OpCode.OP_CHECKSIG
        )

    @property
    def is_pay_to_anchor(self) -> bool:  # OP_1 <4e73>: the keyless P2A output
        return self.raw == bytes([OpCode.OP_1, 0x02, 0x4E, 0x73])

    @property
    def is_taproot(self) -> bool:  # OP_1 <32-byte x-only key> (BIP 341)
        raw = self.raw
        return len(raw) == 34 and raw[0] == OpCode.OP_1 and raw[1] == 32

    @property
    def is_pay_to_witness_script_hash(self) -> bool:  # OP_0 <32-byte sha256> (BIP 141)
        raw = self.raw
        return len(raw) == 34 and raw[0] == OpCode.OP_0 and raw[1] == HASH_SIZE

    @property
    def witness_program(self) -> tuple[int, bytes] | None:
        """Return (version, program) if this is a witness program, like Core's IsWitnessProgram.

        A witness program is a version opcode (OP_0, OP_1-OP_16) then one direct push of
        2-40 bytes, with nothing after it.
        """
        raw = self.raw
        if not 4 <= len(raw) <= 42:
            return None
        if raw[0] != OpCode.OP_0 and not OpCode.OP_1 <= raw[0] <= OpCode.OP_16:
            return None
        if raw[1] + 2 != len(raw):
            return None
        return self.decode_op_n(raw[0]), raw[2:]

    @property
    def is_witness_program(self) -> bool:
        return self.witness_program is not None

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
                raise ScriptError(
                    ScriptErrorCode.BAD_OPCODE, f"push at byte {pc} runs past the end of the script"
                )
            opcode, data, pc = op
            yield opcode, data

    def find_and_delete(self, pattern: Script) -> tuple[Self, int]:
        """Remove each copy of pattern that starts where an opcode starts: Core's FindAndDelete.

        Legacy CHECKSIG uses it to cut the signature out of the script it signs, since a
        signature can't sign itself. Matching is on bytes, so a pattern can span several
        opcodes, and it runs in a single pass. Returns (the new script, matches removed).
        """
        raw, needle = self.raw, pattern.raw
        if not needle:
            return self, 0
        kept = bytearray()
        found = pc = 0
        while True:
            while raw.startswith(needle, pc):  # pc is at an opcode boundary
                pc += len(needle)
                found += 1
            op = get_script_op(raw, pc)
            if op is None:  # the end, or a truncated push: keep the rest as it is
                kept += raw[pc:]
                break
            next_pc = op[2]
            kept += raw[pc:next_pc]
            pc = next_pc
        return (type(self)(bytes(kept)), found) if found else (self, 0)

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


@dataclass(frozen=True, slots=True)
class ScriptWitness:
    """An input's witness: the stack of items a SegWit spend supplies

    Behaves as a read-only sequence of its items; empty (falsy) for a legacy input.

    Attributes:
        stack: The items, bottom of the stack first.
    """

    stack: tuple[bytes, ...] = ()

    def __post_init__(self) -> None:
        items = tuple(self.stack)
        for item in items:
            if not isinstance(item, (bytes, bytearray, memoryview)):
                raise log_error(
                    log, TypeError(f"witness items must be bytes, got {type(item).__name__}")
                )
        object.__setattr__(self, "stack", tuple(bytes(item) for item in items))  # frozen

    @classmethod
    def parse(cls, stream: BinaryIO) -> Self:
        """Read an item count, then each item as a length and its bytes (BIP 144)."""
        count = read_varint(stream)
        return cls(
            tuple(read_exact(stream, read_varint(stream), "witness item") for _ in range(count))
        )

    def serialize(self) -> bytes:
        items = b"".join(encode_varint(len(item)) + item for item in self.stack)
        return encode_varint(len(self.stack)) + items

    @property
    def is_null(self) -> bool:  # Core's IsNull: no items
        return not self.stack

    def __len__(self) -> int:
        return len(self.stack)

    def __iter__(self) -> Iterator[bytes]:
        return iter(self.stack)

    def __getitem__(self, index: int) -> bytes:
        return self.stack[index]

    def __repr__(self) -> str:
        return f"ScriptWitness({', '.join(item.hex() for item in self.stack)})"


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
            raise ScriptError(
                ScriptErrorCode.SCRIPTNUM, f"overflow: {len(encoded)} bytes, max {max_bytes}"
            )
        if required_minimal and not cls._is_minimal(encoded):
            log.debug("non-minimally encoded script number: %s", encoded.hex())
            raise ScriptError(ScriptErrorCode.SCRIPTNUM, f"non-minimally encoded: {encoded.hex()}")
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
