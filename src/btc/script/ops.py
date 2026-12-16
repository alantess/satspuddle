"""Opcode implementations for the script interpreter, following Core's interpreter.cpp.

Each handler takes the run's ``ExecContext`` and the opcode, changes the stacks, and
raises ``ScriptError`` when the script fails. ``OP_HANDLERS`` maps opcodes to handlers;
an opcode missing from it fails as a bad opcode when executed. ``eval_script`` in
interpreter.py reads the script and calls them; pushes and limits are handled there.

Typical usage example:

    ctx = ExecContext(stack=[b"\\x02", b"\\x03"], flags=ScriptFlags.NONE)
    OP_HANDLERS[OpCode.OP_ADD](ctx, OpCode.OP_ADD)  # ctx.stack == [b"\\x05"]
"""

from collections.abc import Callable
from dataclasses import dataclass, field

from btc.hash.hashes import double_sha256, hash160, ripemd160, sha1, sha256
from btc.script.constants import OpCode
from btc.script.flags import ScriptFlags, SigVersion
from btc.script.script import ScriptError, ScriptNum, get_op_name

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
        altstack: The alt stack, empty at the start of each script.
        conditions: The IF/ELSE nesting.
        pc: Offset just past the current instruction.
        code_start: Offset after the last executed OP_CODESEPARATOR; signatures hash
            the script from there.
    """

    stack: list[bytes]
    flags: ScriptFlags
    sig_version: SigVersion = SigVersion.BASE
    altstack: list[bytes] = field(default_factory=list)
    conditions: ConditionStack = field(default_factory=ConditionStack)
    pc: int = 0
    code_start: int = 0

    def need(self, count: int, opcode: int) -> None:
        """Raise unless the stack holds at least count items."""
        if len(self.stack) < count:
            raise ScriptError(
                f"invalid stack operation: {get_op_name(opcode)} needs {count} items, "
                f"stack has {len(self.stack)}"
            )

    def num(self, index: int) -> ScriptNum:
        """Read the item at index (negative, from the top) as a 4-byte script number."""
        return ScriptNum.from_bytes(
            self.stack[index], required_minimal=ScriptFlags.MINIMALDATA in self.flags
        )


type Handler = Callable[[ExecContext, int], None]

# --- push value --------------------------------------------------------------------


def _op_small_int(ctx: ExecContext, opcode: int) -> None:  # OP_1NEGATE, OP_1-OP_16
    ctx.stack.append(ScriptNum(opcode - (OpCode.OP_1 - 1)).to_bytes())


# --- control -------------------------------------------------------------------------


def _op_nop(ctx: ExecContext, opcode: int) -> None:
    pass


def _op_upgradable_nop(ctx: ExecContext, opcode: int) -> None:  # NOP1, NOP4-NOP10
    if ScriptFlags.DISCOURAGE_UPGRADABLE_NOPS in ctx.flags:
        raise ScriptError(f"{get_op_name(opcode)} is reserved for soft forks (discouraged)")


def _op_checklocktimeverify(ctx: ExecContext, opcode: int) -> None:
    if ScriptFlags.CHECKLOCKTIMEVERIFY not in ctx.flags:
        return _op_upgradable_nop(ctx, opcode)  # before BIP 65 it was NOP2
    raise NotImplementedError("OP_CHECKLOCKTIMEVERIFY needs the spending transaction")


def _op_checksequenceverify(ctx: ExecContext, opcode: int) -> None:
    if ScriptFlags.CHECKSEQUENCEVERIFY not in ctx.flags:
        return _op_upgradable_nop(ctx, opcode)  # before BIP 112 it was NOP3
    raise NotImplementedError("OP_CHECKSEQUENCEVERIFY needs the spending transaction")


def _op_if(ctx: ExecContext, opcode: int) -> None:  # OP_IF, OP_NOTIF; runs in skipped branches
    value = False
    if ctx.conditions.all_true:
        ctx.need(1, opcode)
        top = ctx.stack[-1]
        if top not in (FALSE, TRUE):
            if ctx.sig_version is SigVersion.TAPSCRIPT:  # consensus in Tapscript
                raise ScriptError("tapscript minimal if: IF/NOTIF input must be empty or 0x01")
            if ctx.sig_version is SigVersion.WITNESS_V0 and ScriptFlags.MINIMALIF in ctx.flags:
                raise ScriptError("minimal if: IF/NOTIF input must be empty or 0x01")
        value = cast_to_bool(top) != (opcode == OpCode.OP_NOTIF)
        ctx.stack.pop()
    ctx.conditions.push(value)


def _op_else(ctx: ExecContext, opcode: int) -> None:
    if ctx.conditions.empty:
        raise ScriptError("unbalanced conditional: OP_ELSE without OP_IF")
    ctx.conditions.toggle_top()


def _op_endif(ctx: ExecContext, opcode: int) -> None:
    if ctx.conditions.empty:
        raise ScriptError("unbalanced conditional: OP_ENDIF without OP_IF")
    ctx.conditions.pop()


def _op_verify(ctx: ExecContext, opcode: int) -> None:
    ctx.need(1, opcode)
    if not cast_to_bool(ctx.stack[-1]):
        raise ScriptError("OP_VERIFY failed")
    ctx.stack.pop()


def _op_return(ctx: ExecContext, opcode: int) -> None:
    raise ScriptError("OP_RETURN executed")


# --- stack ---------------------------------------------------------------------------


def _op_toaltstack(ctx: ExecContext, opcode: int) -> None:
    ctx.need(1, opcode)
    ctx.altstack.append(ctx.stack.pop())


def _op_fromaltstack(ctx: ExecContext, opcode: int) -> None:
    if not ctx.altstack:
        raise ScriptError("invalid altstack operation: OP_FROMALTSTACK on an empty altstack")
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
            f"invalid stack operation: {get_op_name(opcode)} {n} with {len(ctx.stack)} items"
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
            raise ScriptError("OP_EQUALVERIFY failed")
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
            raise ScriptError("OP_NUMEQUALVERIFY failed")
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


_MULTISIG = (OpCode.OP_CHECKMULTISIG, OpCode.OP_CHECKMULTISIGVERIFY)


def _op_signature(ctx: ExecContext, opcode: int) -> None:  # CHECKSIG family, CHECKSIGADD
    legacy = ctx.sig_version in (SigVersion.BASE, SigVersion.WITNESS_V0)
    if opcode == OpCode.OP_CHECKSIGADD and legacy:
        raise ScriptError("bad opcode: OP_CHECKSIGADD outside Tapscript")
    if opcode in _MULTISIG and ctx.sig_version is SigVersion.TAPSCRIPT:
        raise ScriptError(f"{get_op_name(opcode)} is disabled in Tapscript (use OP_CHECKSIGADD)")
    raise NotImplementedError(f"{get_op_name(opcode)}: signature checks aren't implemented yet")


# --- dispatch ------------------------------------------------------------------------


def _table() -> dict[int, Handler]:
    table: dict[int, Handler] = {OpCode.OP_1NEGATE: _op_small_int}
    table.update(dict.fromkeys(range(OpCode.OP_1, OpCode.OP_16 + 1), _op_small_int))
    table.update(dict.fromkeys(_UNARY, _op_unary))
    table.update(dict.fromkeys(_BINARY, _op_binary))
    table.update(dict.fromkeys(_HASHES, _op_hash))
    upgradable = (OpCode.OP_NOP1, *range(OpCode.OP_NOP4, OpCode.OP_NOP10 + 1))
    table.update(dict.fromkeys(upgradable, _op_upgradable_nop))
    signature_ops = (OpCode.OP_CHECKSIG, OpCode.OP_CHECKSIGVERIFY, *_MULTISIG)
    table.update(dict.fromkeys((*signature_ops, OpCode.OP_CHECKSIGADD), _op_signature))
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
        }
    )
    return table


# Opcodes with no entry (OP_RESERVED, OP_VER, OP_VERIF, undefined bytes, ...) are bad
# opcodes when executed.
OP_HANDLERS: dict[int, Handler] = _table()
