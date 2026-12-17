"""The script interpreter: runs scripts and checks that an input unlocks an output.

``eval_script`` runs one script on a stack, like Core's EvalScript: it reads one
instruction at a time, enforces the limits (script size, push size, op count, stack
size), pushes data, and hands every other opcode to its handler in ops.py.
``verify_script`` is Core's VerifyScript: it runs script_sig, then script_pubkey on what
it left, then a P2SH redeem script, and applies the stack rules the flags enable.
Either raises ``ScriptError`` when the spend is invalid.

Not yet: witness programs, i.e. SegWit v0 and Taproot spends, raise NotImplementedError.

Typical usage example:

    stack = []
    eval_script(stack, Script(bytes([OpCode.OP_2, OpCode.OP_3, OpCode.OP_ADD])))
    stack  # [b"\\x05"]

    checker = TransactionSignatureChecker(tx, index=0, amount=prev_output.value)
    verify_script(tx_in.script_sig, prev_output.script_pubkey, tx_in.witness, flags, checker)
"""

from typing import Final

from btc.script.checker import SignatureChecker
from btc.script.constants import (
    MAX_SCRIPT_ELEMENT_SIZE,
    MAX_SCRIPT_SIZE,
    MAX_STACK_SIZE,
    OpCode,
)
from btc.script.errors import ScriptError, ScriptErrorCode
from btc.script.flags import ScriptFlags, SigVersion
from btc.script.ops import OP_HANDLERS, ExecContext, cast_to_bool
from btc.script.script import Script, ScriptWitness, get_op_name, get_script_op
from btc.utils.log import get_logger, log_error

__all__ = ["cast_to_bool", "check_minimal_push", "eval_script", "verify_script"]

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
    checker: SignatureChecker | None = None,
) -> None:
    """Run script on stack, changing it in place; raise ScriptError if the script fails.

    Args:
        stack: The starting stack, e.g. what script_sig left for script_pubkey.
        script: The script to run.
        flags: Optional rules to enforce on top of the original ones.
        sig_version: BASE for legacy scripts, WITNESS_V0 or TAPSCRIPT inside witnesses.
        checker: Checks signatures and lock times against the spending transaction;
            without one, those checks fail.
    """
    if sig_version is SigVersion.TAPROOT:
        raise log_error(log, ValueError("TAPROOT key path spends run no script: use TAPSCRIPT"))
    raw = script.raw
    legacy_limits = sig_version in (SigVersion.BASE, SigVersion.WITNESS_V0)
    if legacy_limits and len(raw) > MAX_SCRIPT_SIZE:
        log.debug("script size %d exceeds %d", len(raw), MAX_SCRIPT_SIZE)
        raise ScriptError(ScriptErrorCode.SCRIPT_SIZE, f"{len(raw)} bytes, max {MAX_SCRIPT_SIZE}")

    ctx = ExecContext(
        stack=stack,
        flags=flags,
        sig_version=sig_version,
        script=script,
        checker=checker if checker is not None else SignatureChecker(),
    )
    require_minimal = ScriptFlags.MINIMALDATA in flags
    pc = 0
    try:
        while pc < len(raw):
            executing = ctx.conditions.all_true
            op = get_script_op(raw, pc)
            if op is None:
                raise ScriptError(
                    ScriptErrorCode.BAD_OPCODE, f"push at byte {pc} runs past the end"
                )
            opcode, data, ctx.pc = op

            if len(data) > MAX_SCRIPT_ELEMENT_SIZE:
                raise ScriptError(
                    ScriptErrorCode.PUSH_SIZE, f"{len(data)} bytes, max {MAX_SCRIPT_ELEMENT_SIZE}"
                )
            if legacy_limits and opcode > OpCode.OP_16:  # pushes and OP_RESERVED don't count
                ctx.count_ops(1)
            if opcode in DISABLED_OPCODES:
                raise ScriptError(ScriptErrorCode.DISABLED_OPCODE, get_op_name(opcode))
            if (
                opcode == OpCode.OP_CODESEPARATOR
                and sig_version is SigVersion.BASE
                and ScriptFlags.CONST_SCRIPTCODE in flags
            ):
                raise ScriptError(
                    ScriptErrorCode.OP_CODESEPARATOR, "in a legacy script (CONST_SCRIPTCODE)"
                )

            if executing and opcode <= OpCode.OP_PUSHDATA4:
                if require_minimal and not check_minimal_push(data, opcode):
                    raise ScriptError(
                        ScriptErrorCode.MINIMALDATA, f"{len(data)}-byte push isn't the shortest"
                    )
                stack.append(data)
            elif executing or OpCode.OP_IF <= opcode <= OpCode.OP_ENDIF:  # IFs track skips
                handler = OP_HANDLERS.get(opcode)
                if handler is None:
                    raise ScriptError(
                        ScriptErrorCode.BAD_OPCODE, f"{get_op_name(opcode)} ({opcode:#04x})"
                    )
                handler(ctx, opcode)

            if len(stack) + len(ctx.altstack) > MAX_STACK_SIZE:
                raise ScriptError(ScriptErrorCode.STACK_SIZE, f"more than {MAX_STACK_SIZE} items")
            pc = ctx.pc

        if not ctx.conditions.empty:
            raise ScriptError(ScriptErrorCode.UNBALANCED_CONDITIONAL, "OP_IF without OP_ENDIF")
    except ScriptError as e:
        log.debug("script failed at byte %d of %d: %s", pc, len(raw), e)
        raise


def verify_script(
    script_sig: Script,
    script_pubkey: Script,
    witness: ScriptWitness,
    flags: ScriptFlags,
    checker: SignatureChecker,
) -> None:
    """Check that an input unlocks an output; raise ScriptError if it doesn't.

    Args:
        script_sig: The input's unlocking script.
        script_pubkey: The locking script of the output it spends.
        witness: The input's witness stack, empty for a legacy input.
        flags: The rules to enforce; P2SH and WITNESS enable those spend types.
        checker: Checks signatures and lock times against the spending transaction.
    """
    if ScriptFlags.WITNESS in flags and ScriptFlags.P2SH not in flags:
        raise log_error(
            log,
            ValueError(
                "WITNESS needs P2SH: without it, adding P2SH could "
                "make a valid spend invalid, which isn't a soft fork"
            ),
        )
    if ScriptFlags.CLEANSTACK in flags and (ScriptFlags.P2SH | ScriptFlags.WITNESS) not in flags:
        raise log_error(log, ValueError("CLEANSTACK needs P2SH and WITNESS"))
    if ScriptFlags.SIGPUSHONLY in flags and not script_sig.is_push_only:
        raise ScriptError(ScriptErrorCode.SIG_PUSHONLY, "script_sig")

    # Run one after the other on the same stack, not concatenated: otherwise script_sig
    # could end with an op that skips script_pubkey's checks (CVE-2010-5141).
    stack: list[bytes] = []
    eval_script(stack, script_sig, flags, SigVersion.BASE, checker)
    pushed = stack.copy() if ScriptFlags.P2SH in flags else []
    eval_script(stack, script_pubkey, flags, SigVersion.BASE, checker)
    _require_true(stack)

    had_witness = False
    if ScriptFlags.WITNESS in flags and (program := script_pubkey.witness_program):
        had_witness = True
        if script_sig.raw:  # anything here could be changed without breaking a signature
            raise ScriptError(ScriptErrorCode.WITNESS_MALLEATED, "script_sig must be empty")
        _verify_witness_program(witness, *program, flags, checker, is_p2sh=False)
        del stack[1:]  # the witness ran on its own stack: nothing left for CLEANSTACK

    if ScriptFlags.P2SH in flags and script_pubkey.is_p2sh:  # BIP 16
        if not script_sig.is_push_only:
            raise ScriptError(ScriptErrorCode.SIG_PUSHONLY, "a P2SH script_sig may only push")
        # script_pubkey only checked the last push's hash: now run it as a script, on the
        # rest of what script_sig pushed. Never empty, or the hash check would have failed.
        stack = pushed
        redeem_script = Script(stack.pop())
        eval_script(stack, redeem_script, flags, SigVersion.BASE, checker)
        _require_true(stack)

        if ScriptFlags.WITNESS in flags and (program := redeem_script.witness_program):
            had_witness = True
            if script_sig != Script().push_data(redeem_script.raw):
                raise ScriptError(
                    ScriptErrorCode.WITNESS_MALLEATED_P2SH,
                    "script_sig must be exactly one push of the redeem script",
                )
            _verify_witness_program(witness, *program, flags, checker, is_p2sh=True)
            del stack[1:]

    # Only now: before P2SH ran, the redeem script and its inputs were still on the stack.
    if ScriptFlags.CLEANSTACK in flags and len(stack) != 1:
        raise ScriptError(ScriptErrorCode.CLEANSTACK, f"{len(stack)} items left, expected 1")
    if ScriptFlags.WITNESS in flags and not had_witness and not witness.is_null:
        raise ScriptError(ScriptErrorCode.WITNESS_UNEXPECTED, f"{len(witness)} witness items")


def _require_true(stack: list[bytes]) -> None:
    if not stack:
        raise ScriptError(ScriptErrorCode.EVAL_FALSE, "empty stack")
    if not cast_to_bool(stack[-1]):
        raise ScriptError(ScriptErrorCode.EVAL_FALSE, f"top item {stack[-1].hex() or '<empty>'}")


def _verify_witness_program(
    witness: ScriptWitness,
    version: int,
    program: bytes,
    flags: ScriptFlags,
    checker: SignatureChecker,
    is_p2sh: bool,
) -> None:
    """Check a SegWit spend: P2WPKH, P2WSH (BIP 141), Taproot (BIP 341) or a future version."""
    raise NotImplementedError(f"witness v{version} spends (BIP 141/341) aren't implemented yet")
