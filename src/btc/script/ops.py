"""Opcode implementations for the script interpreter, following Core's interpreter.cpp.

Each handler takes the run's ``ExecContext`` and the opcode, changes the stacks, and
raises ``ScriptError`` when the script fails. ``OP_HANDLERS`` maps opcodes to handlers;
an opcode missing from it fails as a bad opcode when executed. ``eval_script`` in
interpreter.py reads the script and calls them; pushes and limits are handled there.
Signature and lock time opcodes ask the context's ``SignatureChecker`` about the
spending transaction.

Typical usage example:

    ctx = ExecContext(stack=[b"\\x02", b"\\x03"], flags=ScriptFlags.NONE)
    OP_HANDLERS[OpCode.OP_ADD](ctx, OpCode.OP_ADD)  # ctx.stack == [b"\\x05"]
"""

from collections.abc import Callable
from dataclasses import dataclass, field

from btc.hash.hashes import double_sha256, hash160, ripemd160, sha1, sha256
from btc.script.checker import SignatureChecker
from btc.script.constants import (
    DEFAULT_MAX_BYTES,
    MAX_OPS_PER_SCRIPT,
    MAX_PUBKEYS_PER_MULTISIG,
    OpCode,
)
from btc.script.errors import ScriptError, ScriptErrorCode
from btc.script.flags import ScriptFlags, SigVersion
from btc.script.script import Script, ScriptNum, get_op_name
from btc.script.sigencoding import check_pubkey_encoding, check_signature_encoding
from btc.tx.constants import SEQUENCE_LOCKTIME_DISABLE_FLAG

__all__ = ["FALSE", "OP_HANDLERS", "TRUE", "ConditionStack", "ExecContext", "cast_to_bool"]

TRUE = b"\x01"
FALSE = b""


def cast_to_bool(item: bytes) -> bool:
    """False for empty, all zeros, or zeros ending in 0x80 (negative zero); else True."""
    for i, byte in enumerate(item):
        if byte:
            return not (i == len(item) - 1 and byte == 0x80)
    return False


class ConditionStack:
    """The IF/ELSE nesting of a run, like Core's ConditionStack.

    Stores only the depth and where the first false branch is, so each operation is O(1)
    however deep the nesting (deep IFs were once a denial-of-service vector).
    """

    __slots__ = ("_first_false", "_size")

    def __init__(self) -> None:
        self._size = 0
        self._first_false: int | None = None

    @property
    def empty(self) -> bool:
        return self._size == 0

    @property
    def all_true(self) -> bool:  # True when the current branch executes
        return self._first_false is None

    def push(self, value: bool) -> None:
        if not value and self._first_false is None:
            self._first_false = self._size
        self._size += 1

    def pop(self) -> None:
        self._size -= 1
        if self._first_false == self._size:
            self._first_false = None

    def toggle_top(self) -> None:
        if self._first_false is None:
            self._first_false = self._size - 1  # top was true: now the first false
        elif self._first_false == self._size - 1:
            self._first_false = None  # top was the only false one: all true again
        # else a false branch below the top still disables execution: nothing changes


@dataclass(slots=True)
class ExecContext:
    """The state of one script run.

    Attributes:
        stack: The main stack, shared with the caller (script_sig's result feeds script_pubkey).
        flags: The rules being enforced.
        sig_version: Legacy, SegWit v0 or Tapscript rules.
        script: The script being run.
        checker: Answers signature and lock time checks for the spending transaction.
        altstack: The alt stack, empty at the start of each script.
        conditions: The IF/ELSE nesting.
        pc: Offset just past the current instruction.
        code_start: Offset after the last executed OP_CODESEPARATOR; signatures hash
            the script from there.
        op_count: Opcodes counted toward the 201 limit, plus the keys of each CHECKMULTISIG.
    """

    stack: list[bytes]
    flags: ScriptFlags
    sig_version: SigVersion = SigVersion.BASE
    script: Script = field(default_factory=Script)
    checker: SignatureChecker = field(default_factory=SignatureChecker)
    altstack: list[bytes] = field(default_factory=list)
    conditions: ConditionStack = field(default_factory=ConditionStack)
    pc: int = 0
    code_start: int = 0
    op_count: int = 0

    def need(self, count: int, opcode: int) -> None:
        """Raise unless the stack holds at least count items."""
        if len(self.stack) < count:
            raise ScriptError(
                ScriptErrorCode.INVALID_STACK_OPERATION,
                f"{get_op_name(opcode)} needs {count} item{'s' * (count > 1)}, stack has {len(self.stack)}",
            )

    def num(self, index: int, max_bytes: int = DEFAULT_MAX_BYTES) -> ScriptNum:
        """Read the item at index (negative, from the top) as a script number."""
        return ScriptNum.from_bytes(
            self.stack[index], ScriptFlags.MINIMALDATA in self.flags, max_bytes
        )

    def count_ops(self, count: int) -> None:
        """Add count to the op count; raise once it passes the limit."""
        self.op_count += count
        if self.op_count > MAX_OPS_PER_SCRIPT:
            raise ScriptError(ScriptErrorCode.OP_COUNT, f"more than {MAX_OPS_PER_SCRIPT} opcodes")

    def script_code(self) -> Script:
        """The part of the script a signature commits to: from the last OP_CODESEPARATOR."""
        return Script(self.script.raw[self.code_start :])


type Handler = Callable[[ExecContext, int], None]

# --- push value --------------------------------------------------------------------


def _op_small_int(ctx: ExecContext, opcode: int) -> None:  # OP_1NEGATE, OP_1-OP_16
    ctx.stack.append(ScriptNum(opcode - (OpCode.OP_1 - 1)).to_bytes())


# --- control -------------------------------------------------------------------------


def _op_nop(ctx: ExecContext, opcode: int) -> None:
    pass


def _op_upgradable_nop(ctx: ExecContext, opcode: int) -> None:  # NOP1, NOP4-NOP10
    if ScriptFlags.DISCOURAGE_UPGRADABLE_NOPS in ctx.flags:
        raise ScriptError(ScriptErrorCode.DISCOURAGE_UPGRADABLE_NOPS, get_op_name(opcode))


def _lock_operand(ctx: ExecContext, opcode: int) -> int:
    """Read the stack top as a lock time: 5 bytes allowed, since lock times are uint32."""
    ctx.need(1, opcode)
    value = int(ctx.num(-1, max_bytes=5))
    if value < 0:  # a script computing the operand can put "0 OP_MAX" first to clamp it
        raise ScriptError(ScriptErrorCode.NEGATIVE_LOCKTIME, f"{get_op_name(opcode)} {value}")
    return value


def _op_checklocktimeverify(ctx: ExecContext, opcode: int) -> None:  # BIP 65, was NOP2
    if ScriptFlags.CHECKLOCKTIMEVERIFY not in ctx.flags:
        return  # a plain NOP: unlike NOP1 and NOP4-NOP10, never discouraged
    lock_time = _lock_operand(ctx, opcode)
    if not ctx.checker.check_lock_time(lock_time):
        raise ScriptError(ScriptErrorCode.UNSATISFIED_LOCKTIME, f"lock time {lock_time}")


def _op_checksequenceverify(ctx: ExecContext, opcode: int) -> None:  # BIP 112, was NOP3
    if ScriptFlags.CHECKSEQUENCEVERIFY not in ctx.flags:
        return  # a plain NOP, as for CHECKLOCKTIMEVERIFY
    sequence = _lock_operand(ctx, opcode)
    if sequence & SEQUENCE_LOCKTIME_DISABLE_FLAG:
        return  # reserved for future soft forks: a NOP until then
    if not ctx.checker.check_sequence(sequence):
        raise ScriptError(ScriptErrorCode.UNSATISFIED_LOCKTIME, f"sequence {sequence:#x}")


def _op_if(ctx: ExecContext, opcode: int) -> None:  # OP_IF, OP_NOTIF; runs in skipped branches
    value = False
    if ctx.conditions.all_true:
        ctx.need(1, opcode)
        top = ctx.stack[-1]
        if top not in (FALSE, TRUE):
            if ctx.sig_version is SigVersion.TAPSCRIPT:  # consensus in Tapscript
                raise ScriptError(ScriptErrorCode.TAPSCRIPT_MINIMALIF, f"input {top.hex()}")
            if ctx.sig_version is SigVersion.WITNESS_V0 and ScriptFlags.MINIMALIF in ctx.flags:
                raise ScriptError(ScriptErrorCode.MINIMALIF, f"input {top.hex()}")
        value = cast_to_bool(top) != (opcode == OpCode.OP_NOTIF)
        ctx.stack.pop()
    ctx.conditions.push(value)


def _op_else(ctx: ExecContext, opcode: int) -> None:
    if ctx.conditions.empty:
        raise ScriptError(ScriptErrorCode.UNBALANCED_CONDITIONAL, "OP_ELSE without OP_IF")
    ctx.conditions.toggle_top()


def _op_endif(ctx: ExecContext, opcode: int) -> None:
    if ctx.conditions.empty:
        raise ScriptError(ScriptErrorCode.UNBALANCED_CONDITIONAL, "OP_ENDIF without OP_IF")
    ctx.conditions.pop()


def _op_verify(ctx: ExecContext, opcode: int) -> None:
    ctx.need(1, opcode)
    if not cast_to_bool(ctx.stack[-1]):
        raise ScriptError(ScriptErrorCode.VERIFY)
    ctx.stack.pop()


def _op_return(ctx: ExecContext, opcode: int) -> None:
    raise ScriptError(ScriptErrorCode.OP_RETURN)


# --- stack ---------------------------------------------------------------------------


def _op_toaltstack(ctx: ExecContext, opcode: int) -> None:
    ctx.need(1, opcode)
    ctx.altstack.append(ctx.stack.pop())


def _op_fromaltstack(ctx: ExecContext, opcode: int) -> None:
    if not ctx.altstack:
        raise ScriptError(
            ScriptErrorCode.INVALID_ALTSTACK_OPERATION, "OP_FROMALTSTACK on an empty altstack"
        )
    ctx.stack.append(ctx.altstack.pop())


def _op_2drop(ctx: ExecContext, opcode: int) -> None:  # (x1 x2 -- )
    ctx.need(2, opcode)
    del ctx.stack[-2:]


def _op_2dup(ctx: ExecContext, opcode: int) -> None:  # (x1 x2 -- x1 x2 x1 x2)
    ctx.need(2, opcode)
    ctx.stack.extend(ctx.stack[-2:])


def _op_3dup(ctx: ExecContext, opcode: int) -> None:  # (x1 x2 x3 -- x1 x2 x3 x1 x2 x3)
    ctx.need(3, opcode)
    ctx.stack.extend(ctx.stack[-3:])


def _op_2over(ctx: ExecContext, opcode: int) -> None:  # (x1 x2 x3 x4 -- x1 x2 x3 x4 x1 x2)
    ctx.need(4, opcode)
    ctx.stack.extend(ctx.stack[-4:-2])


def _op_2rot(ctx: ExecContext, opcode: int) -> None:  # (x1 x2 x3 x4 x5 x6 -- x3 x4 x5 x6 x1 x2)
    ctx.need(6, opcode)
    moved = ctx.stack[-6:-4]
    del ctx.stack[-6:-4]
    ctx.stack.extend(moved)


def _op_2swap(ctx: ExecContext, opcode: int) -> None:  # (x1 x2 x3 x4 -- x3 x4 x1 x2)
    ctx.need(4, opcode)
    ctx.stack[-4:] = ctx.stack[-2:] + ctx.stack[-4:-2]


def _op_ifdup(ctx: ExecContext, opcode: int) -> None:  # (x -- 0 | x x)
    ctx.need(1, opcode)
    if cast_to_bool(ctx.stack[-1]):
        ctx.stack.append(ctx.stack[-1])


def _op_depth(ctx: ExecContext, opcode: int) -> None:  # ( -- stack size)
    ctx.stack.append(ScriptNum(len(ctx.stack)).to_bytes())


def _op_drop(ctx: ExecContext, opcode: int) -> None:  # (x -- )
    ctx.need(1, opcode)
    ctx.stack.pop()


def _op_dup(ctx: ExecContext, opcode: int) -> None:  # (x -- x x)
    ctx.need(1, opcode)
    ctx.stack.append(ctx.stack[-1])


def _op_nip(ctx: ExecContext, opcode: int) -> None:  # (x1 x2 -- x2)
    ctx.need(2, opcode)
    del ctx.stack[-2]


def _op_over(ctx: ExecContext, opcode: int) -> None:  # (x1 x2 -- x1 x2 x1)
    ctx.need(2, opcode)
    ctx.stack.append(ctx.stack[-2])


def _op_pick_roll(ctx: ExecContext, opcode: int) -> None:  # (xn ... x0 n -- xn ... x0 xn)
    ctx.need(2, opcode)
    n = ctx.num(-1).clamp()
    ctx.stack.pop()
    if not 0 <= n < len(ctx.stack):
        raise ScriptError(
            ScriptErrorCode.INVALID_STACK_OPERATION,
            f"{get_op_name(opcode)} {n} with {len(ctx.stack)} items",
        )
    item = ctx.stack[-n - 1]
    if opcode == OpCode.OP_ROLL:
        del ctx.stack[-n - 1]
    ctx.stack.append(item)


def _op_rot(ctx: ExecContext, opcode: int) -> None:  # (x1 x2 x3 -- x2 x3 x1)
    ctx.need(3, opcode)
    ctx.stack.append(ctx.stack.pop(-3))


def _op_swap(ctx: ExecContext, opcode: int) -> None:  # (x1 x2 -- x2 x1)
    ctx.need(2, opcode)
    ctx.stack[-2], ctx.stack[-1] = ctx.stack[-1], ctx.stack[-2]


def _op_tuck(ctx: ExecContext, opcode: int) -> None:  # (x1 x2 -- x2 x1 x2)
    ctx.need(2, opcode)
    ctx.stack.insert(-2, ctx.stack[-1])


def _op_size(ctx: ExecContext, opcode: int) -> None:  # (x -- x size)
    ctx.need(1, opcode)
    ctx.stack.append(ScriptNum(len(ctx.stack[-1])).to_bytes())


# --- bitwise logic -------------------------------------------------------------------


def _op_equal(ctx: ExecContext, opcode: int) -> None:  # (x1 x2 -- bool); VERIFY pops it
    ctx.need(2, opcode)
    equal = ctx.stack.pop() == ctx.stack.pop()
    if opcode == OpCode.OP_EQUALVERIFY:
        if not equal:
            raise ScriptError(ScriptErrorCode.EQUALVERIFY)
    else:
        ctx.stack.append(TRUE if equal else FALSE)


# --- numeric -------------------------------------------------------------------------

_UNARY: dict[int, Callable[[ScriptNum], ScriptNum | int]] = {
    OpCode.OP_1ADD: lambda a: a + 1,
    OpCode.OP_1SUB: lambda a: a - 1,
    OpCode.OP_NEGATE: lambda a: -a,
    OpCode.OP_ABS: lambda a: -a if a < 0 else a,
    OpCode.OP_NOT: lambda a: int(a == 0),
    OpCode.OP_0NOTEQUAL: lambda a: int(a != 0),
}

_BINARY: dict[int, Callable[[ScriptNum, ScriptNum], ScriptNum | int]] = {
    OpCode.OP_ADD: lambda a, b: a + b,
    OpCode.OP_SUB: lambda a, b: a - b,
    OpCode.OP_BOOLAND: lambda a, b: int(a != 0 and b != 0),
    OpCode.OP_BOOLOR: lambda a, b: int(a != 0 or b != 0),
    OpCode.OP_NUMEQUAL: lambda a, b: int(a == b),
    OpCode.OP_NUMEQUALVERIFY: lambda a, b: int(a == b),
    OpCode.OP_NUMNOTEQUAL: lambda a, b: int(a != b),
    OpCode.OP_LESSTHAN: lambda a, b: int(a < b),
    OpCode.OP_GREATERTHAN: lambda a, b: int(a > b),
    OpCode.OP_LESSTHANOREQUAL: lambda a, b: int(a <= b),
    OpCode.OP_GREATERTHANOREQUAL: lambda a, b: int(a >= b),
    OpCode.OP_MIN: lambda a, b: min(a, b),
    OpCode.OP_MAX: lambda a, b: max(a, b),
}


def _push_num(ctx: ExecContext, result: ScriptNum | int) -> None:
    ctx.stack.append(ScriptNum(int(result)).to_bytes())


def _op_unary(ctx: ExecContext, opcode: int) -> None:  # (a -- out)
    ctx.need(1, opcode)
    a = ctx.num(-1)
    ctx.stack.pop()
    _push_num(ctx, _UNARY[opcode](a))


def _op_binary(ctx: ExecContext, opcode: int) -> None:  # (a b -- out)
    ctx.need(2, opcode)
    a, b = ctx.num(-2), ctx.num(-1)
    del ctx.stack[-2:]
    result = _BINARY[opcode](a, b)
    if opcode == OpCode.OP_NUMEQUALVERIFY:
        if not result:
            raise ScriptError(ScriptErrorCode.NUMEQUALVERIFY)
        return
    _push_num(ctx, result)


def _op_within(ctx: ExecContext, opcode: int) -> None:  # (x min max -- min <= x < max)
    ctx.need(3, opcode)
    x, low, high = ctx.num(-3), ctx.num(-2), ctx.num(-1)
    del ctx.stack[-3:]
    ctx.stack.append(TRUE if low <= x < high else FALSE)


# --- crypto --------------------------------------------------------------------------

_HASHES: dict[int, Callable[[bytes], bytes]] = {
    OpCode.OP_RIPEMD160: ripemd160,
    OpCode.OP_SHA1: sha1,
    OpCode.OP_SHA256: sha256,
    OpCode.OP_HASH160: hash160,
    OpCode.OP_HASH256: double_sha256,
}


def _op_hash(ctx: ExecContext, opcode: int) -> None:  # (x -- hash(x))
    ctx.need(1, opcode)
    ctx.stack[-1] = _HASHES[opcode](ctx.stack[-1])


def _op_codeseparator(ctx: ExecContext, opcode: int) -> None:
    ctx.code_start = ctx.pc  # the signature hash covers the script from here on


# --- signatures ----------------------------------------------------------------------


def _signed_script(ctx: ExecContext, sigs: list[bytes]) -> Script:
    """The script code that sigs commit to."""
    script_code = ctx.script_code()
    if ctx.sig_version is not SigVersion.BASE:
        return script_code
    # A signature can't sign itself: legacy scripts cut each one out first. (SegWit
    # dropped this, so a signature is never found in what it signs.)
    for sig in sigs:
        script_code, found = script_code.find_and_delete(Script().push_data(sig))
        if found and ScriptFlags.CONST_SCRIPTCODE in ctx.flags:
            raise ScriptError(ScriptErrorCode.SIG_FINDANDDELETE, "signature found in its script")
    return script_code


def _check_signature(ctx: ExecContext, sig: bytes, pubkey: bytes, script_code: Script) -> bool:
    """Check the encodings the flags require (raising if broken), then the signature."""
    check_signature_encoding(sig, ctx.flags)
    check_pubkey_encoding(pubkey, ctx.flags, ctx.sig_version)
    return ctx.checker.check_ecdsa_signature(sig, pubkey, script_code, ctx.sig_version)


def _push_result(
    ctx: ExecContext, opcode: int, success: bool, verify_error: ScriptErrorCode
) -> None:
    """Push the check's result, or for the VERIFY variants fail unless it passed."""
    if opcode in (OpCode.OP_CHECKSIGVERIFY, OpCode.OP_CHECKMULTISIGVERIFY):
        if not success:
            raise ScriptError(verify_error)
    else:
        ctx.stack.append(TRUE if success else FALSE)


def _op_checksig(ctx: ExecContext, opcode: int) -> None:  # (sig pubkey -- bool)
    ctx.need(2, opcode)
    if ctx.sig_version is SigVersion.TAPSCRIPT:
        raise NotImplementedError("Tapscript signature checks (BIP 342)")
    sig, pubkey = ctx.stack[-2], ctx.stack[-1]
    success = _check_signature(ctx, sig, pubkey, _signed_script(ctx, [sig]))
    if not success and sig and ScriptFlags.NULLFAIL in ctx.flags:
        raise ScriptError(ScriptErrorCode.SIG_NULLFAIL, "a failed signature must be empty")
    del ctx.stack[-2:]
    _push_result(ctx, opcode, success, ScriptErrorCode.CHECKSIGVERIFY)


def _op_checkmultisig(ctx: ExecContext, opcode: int) -> None:
    # (dummy [sig ...] sig_count [pubkey ...] key_count -- bool)
    if ctx.sig_version is SigVersion.TAPSCRIPT:
        raise ScriptError(ScriptErrorCode.TAPSCRIPT_CHECKMULTISIG, get_op_name(opcode))
    ctx.need(1, opcode)
    key_count = int(ctx.num(-1))
    if not 0 <= key_count <= MAX_PUBKEYS_PER_MULTISIG:
        raise ScriptError(ScriptErrorCode.PUBKEY_COUNT, f"{key_count} keys")
    ctx.count_ops(key_count)  # each key costs an op
    ctx.need(key_count + 2, opcode)
    sig_count = int(ctx.num(-key_count - 2))
    if not 0 <= sig_count <= key_count:
        raise ScriptError(ScriptErrorCode.SIG_COUNT, f"{sig_count} signatures, {key_count} keys")
    arg_count = key_count + sig_count + 2
    ctx.need(arg_count + 1, opcode)  # + the dummy

    # Both lists start nearest the top: the last key and the last signature pushed.
    keys = ctx.stack[-2 : -key_count - 2 : -1]
    sigs = ctx.stack[-key_count - 3 : -arg_count - 1 : -1]
    script_code = _signed_script(ctx, sigs)

    # Signatures must be in key order: each key gets one try, so a signature that matches
    # no remaining key fails the whole check.
    matched = tried = 0
    success = True
    while success and matched < sig_count:
        if _check_signature(ctx, sigs[matched], keys[tried], script_code):
            matched += 1
        tried += 1
        success = sig_count - matched <= key_count - tried  # enough keys left?

    if not success and ScriptFlags.NULLFAIL in ctx.flags and any(sigs):
        raise ScriptError(ScriptErrorCode.SIG_NULLFAIL, "a failed signature must be empty")
    del ctx.stack[-arg_count:]
    # A bug in the original makes it pop one extra item; BIP 147 requires it to be empty.
    if ScriptFlags.NULLDUMMY in ctx.flags and ctx.stack[-1]:
        raise ScriptError(ScriptErrorCode.SIG_NULLDUMMY, f"dummy {ctx.stack[-1].hex()}")
    ctx.stack.pop()
    _push_result(ctx, opcode, success, ScriptErrorCode.CHECKMULTISIGVERIFY)


def _op_checksigadd(ctx: ExecContext, opcode: int) -> None:  # Tapscript only (BIP 342)
    if ctx.sig_version is not SigVersion.TAPSCRIPT:
        raise ScriptError(ScriptErrorCode.BAD_OPCODE, "OP_CHECKSIGADD outside Tapscript")
    raise NotImplementedError("Tapscript signature checks (BIP 342)")


# --- dispatch ------------------------------------------------------------------------


def _table() -> dict[int, Handler]:
    table: dict[int, Handler] = {OpCode.OP_1NEGATE: _op_small_int}
    table.update(dict.fromkeys(range(OpCode.OP_1, OpCode.OP_16 + 1), _op_small_int))
    table.update(dict.fromkeys(_UNARY, _op_unary))
    table.update(dict.fromkeys(_BINARY, _op_binary))
    table.update(dict.fromkeys(_HASHES, _op_hash))
    upgradable = (OpCode.OP_NOP1, *range(OpCode.OP_NOP4, OpCode.OP_NOP10 + 1))
    table.update(dict.fromkeys(upgradable, _op_upgradable_nop))
    table.update(
        {
            OpCode.OP_NOP: _op_nop,
            OpCode.OP_CHECKLOCKTIMEVERIFY: _op_checklocktimeverify,
            OpCode.OP_CHECKSEQUENCEVERIFY: _op_checksequenceverify,
            OpCode.OP_IF: _op_if,
            OpCode.OP_NOTIF: _op_if,
            OpCode.OP_ELSE: _op_else,
            OpCode.OP_ENDIF: _op_endif,
            OpCode.OP_VERIFY: _op_verify,
            OpCode.OP_RETURN: _op_return,
            OpCode.OP_TOALTSTACK: _op_toaltstack,
            OpCode.OP_FROMALTSTACK: _op_fromaltstack,
            OpCode.OP_2DROP: _op_2drop,
            OpCode.OP_2DUP: _op_2dup,
            OpCode.OP_3DUP: _op_3dup,
            OpCode.OP_2OVER: _op_2over,
            OpCode.OP_2ROT: _op_2rot,
            OpCode.OP_2SWAP: _op_2swap,
            OpCode.OP_IFDUP: _op_ifdup,
            OpCode.OP_DEPTH: _op_depth,
            OpCode.OP_DROP: _op_drop,
            OpCode.OP_DUP: _op_dup,
            OpCode.OP_NIP: _op_nip,
            OpCode.OP_OVER: _op_over,
            OpCode.OP_PICK: _op_pick_roll,
            OpCode.OP_ROLL: _op_pick_roll,
            OpCode.OP_ROT: _op_rot,
            OpCode.OP_SWAP: _op_swap,
            OpCode.OP_TUCK: _op_tuck,
            OpCode.OP_SIZE: _op_size,
            OpCode.OP_EQUAL: _op_equal,
            OpCode.OP_EQUALVERIFY: _op_equal,
            OpCode.OP_WITHIN: _op_within,
            OpCode.OP_CODESEPARATOR: _op_codeseparator,
            OpCode.OP_CHECKSIG: _op_checksig,
            OpCode.OP_CHECKSIGVERIFY: _op_checksig,
            OpCode.OP_CHECKMULTISIG: _op_checkmultisig,
            OpCode.OP_CHECKMULTISIGVERIFY: _op_checkmultisig,
            OpCode.OP_CHECKSIGADD: _op_checksigadd,
        }
    )
    return table


# Opcodes with no entry (OP_RESERVED, OP_VER, OP_VERIF, undefined bytes, ...) are bad
# opcodes when executed.
OP_HANDLERS: dict[int, Handler] = _table()
