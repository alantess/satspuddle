"""The script interpreter: runs a script on a stack, like Core's EvalScript.

``eval_script`` reads one instruction at a time, enforces the limits (script size,
push size, op count, stack size), pushes data, and hands every other opcode to its
handler in ops.py. A failing script raises ``ScriptError``.

Not yet: signature checks (OP_CHECKSIG family), OP_CHECKLOCKTIMEVERIFY and
OP_CHECKSEQUENCEVERIFY when their flags are on (both raise NotImplementedError), and
verify_script (script_sig + script_pubkey, P2SH, SegWit, Taproot).

Typical usage example:

    stack = []
    eval_script(stack, Script(bytes([OpCode.OP_2, OpCode.OP_3, OpCode.OP_ADD])))
    stack  # [b"\\x05"]
"""

from typing import Final

from btc.script.constants import (
    MAX_OPS_PER_SCRIPT,
    MAX_SCRIPT_ELEMENT_SIZE,
    MAX_SCRIPT_SIZE,
    MAX_STACK_SIZE,
    OpCode,
)
from btc.script.flags import ScriptFlags, SigVersion
from btc.script.ops import OP_HANDLERS, ExecContext, cast_to_bool
from btc.script.script import Script, ScriptError, get_op_name, get_script_op
from btc.utils.log import get_logger

__all__ = ["cast_to_bool", "check_minimal_push", "eval_script"]

log = get_logger("interpreter")

# Disabled after CVE-2010-5137: they fail the script even in an unexecuted branch.
DISABLED_OPCODES: Final = frozenset(
    {
        OpCode.OP_CAT,
        OpCode.OP_SUBSTR,
        OpCode.OP_LEFT,
        OpCode.OP_RIGHT,
        OpCode.OP_INVERT,
        OpCode.OP_AND,
        OpCode.OP_OR,
        OpCode.OP_XOR,
        OpCode.OP_2MUL,
        OpCode.OP_2DIV,
        OpCode.OP_MUL,
        OpCode.OP_DIV,
        OpCode.OP_MOD,
        OpCode.OP_LSHIFT,
        OpCode.OP_RSHIFT,
    }
)


def check_minimal_push(data: bytes, opcode: int) -> bool:
    """True if data was pushed the shortest way: the MINIMALDATA rule."""
    size = len(data)
    if size == 0:
        return opcode == OpCode.OP_0
    if size == 1 and 1 <= data[0] <= 16:
        return False  # should be OP_1-OP_16
    if data == b"\x81":
        return False  # should be OP_1NEGATE
    if size < OpCode.OP_PUSHDATA1:
        return opcode == size  # direct push
    if size <= 0xFF:
        return opcode == OpCode.OP_PUSHDATA1
    if size <= 0xFFFF:
        return opcode == OpCode.OP_PUSHDATA2
    return True


def eval_script(
    stack: list[bytes],
    script: Script,
    flags: ScriptFlags = ScriptFlags.NONE,
    sig_version: SigVersion = SigVersion.BASE,
) -> None:
    """Run script on stack, changing it in place; raise ScriptError if the script fails.

    Args:
        stack: The starting stack, e.g. what script_sig left for script_pubkey.
        script: The script to run.
        flags: Optional rules to enforce on top of the original ones.
        sig_version: BASE for legacy scripts, WITNESS_V0 or TAPSCRIPT inside witnesses.
    """
    if sig_version is SigVersion.TAPROOT:
        raise ValueError("TAPROOT key path spends run no script: use TAPSCRIPT")
    raw = script.raw
    legacy_limits = sig_version in (SigVersion.BASE, SigVersion.WITNESS_V0)
    if legacy_limits and len(raw) > MAX_SCRIPT_SIZE:
        log.debug("script size %d exceeds %d", len(raw), MAX_SCRIPT_SIZE)
        raise ScriptError(f"script size: {len(raw)} bytes, max {MAX_SCRIPT_SIZE}")

    ctx = ExecContext(stack, flags, sig_version)
    require_minimal = ScriptFlags.MINIMALDATA in flags
    op_count = 0
    pc = 0
    try:
        while pc < len(raw):
            executing = ctx.conditions.all_true
            op = get_script_op(raw, pc)
            if op is None:
                raise ScriptError(f"bad opcode: push at byte {pc} runs past the end")
            opcode, data, ctx.pc = op

            if len(data) > MAX_SCRIPT_ELEMENT_SIZE:
                raise ScriptError(f"push size: {len(data)} bytes, max {MAX_SCRIPT_ELEMENT_SIZE}")
            if legacy_limits and opcode > OpCode.OP_16:  # pushes and OP_RESERVED don't count
                op_count += 1
                if op_count > MAX_OPS_PER_SCRIPT:
                    raise ScriptError(f"op count: more than {MAX_OPS_PER_SCRIPT} opcodes")
            if opcode in DISABLED_OPCODES:
                raise ScriptError(f"disabled opcode: {get_op_name(opcode)}")
            if (
                opcode == OpCode.OP_CODESEPARATOR
                and sig_version is SigVersion.BASE
                and ScriptFlags.CONST_SCRIPTCODE in flags
            ):
                raise ScriptError("OP_CODESEPARATOR in a legacy script (CONST_SCRIPTCODE)")

            if executing and opcode <= OpCode.OP_PUSHDATA4:
                if require_minimal and not check_minimal_push(data, opcode):
                    raise ScriptError(f"minimal data: {len(data)}-byte push isn't the shortest")
                stack.append(data)
            elif executing or OpCode.OP_IF <= opcode <= OpCode.OP_ENDIF:  # IFs track skips
                handler = OP_HANDLERS.get(opcode)
                if handler is None:
                    raise ScriptError(f"bad opcode: {get_op_name(opcode)} ({opcode:#04x})")
                handler(ctx, opcode)

            if len(stack) + len(ctx.altstack) > MAX_STACK_SIZE:
                raise ScriptError(f"stack size: more than {MAX_STACK_SIZE} items")
            pc = ctx.pc

        if not ctx.conditions.empty:
            raise ScriptError("unbalanced conditional: OP_IF without OP_ENDIF")
    except ScriptError as e:
        log.debug("script failed at byte %d of %d: %s", pc, len(raw), e)
        raise
