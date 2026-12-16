"""Tests for the script interpreter, using Bitcoin Core's script_tests.json.

tests/data/script_tests.json is Core's file from v31.1 (src/test/data, MIT licence).
Each vector runs script_sig then script_pubkey on one stack and expects success or
failure. Vectors that need parts not written yet (signatures, timelocks, P2SH, SegWit,
CLEANSTACK, SIGPUSHONLY) are left out by rule, not skipped, and the count is checked.

Typical usage example:

    uv run pytest tests/test_interpreter.py
"""

import json
from pathlib import Path

import pytest

from btc.script.constants import OpCode
from btc.script.flags import ScriptFlags
from btc.script.interpreter import cast_to_bool, check_minimal_push, eval_script
from btc.script.ops import ConditionStack
from btc.script.script import Script, ScriptError, get_op_name

VECTORS = Path(__file__).parent / "data" / "script_tests.json"

# Core's ParseOpCode accepts OP_RESERVED and OP_NOP and above, with or without "OP_".
_OP_NAMES = {
    name: op
    for op in range(OpCode.OP_NOP, OpCode.OP_CHECKSIGADD + 1)
    for name in (get_op_name(op), get_op_name(op).removeprefix("OP_"))
} | {"OP_RESERVED": OpCode.OP_RESERVED, "RESERVED": OpCode.OP_RESERVED}

_SIGNATURE_OPS = {
    OpCode.OP_CHECKSIG,
    OpCode.OP_CHECKSIGVERIFY,
    OpCode.OP_CHECKMULTISIG,
    OpCode.OP_CHECKMULTISIGVERIFY,
}


def parse_test_script(text: str) -> Script:
    """Build a script from Core's test notation, like ParseScript in core_read.cpp."""
    script = Script()
    for word in text.split():
        if word.isdigit() or (word[0] == "-" and word[1:].isdigit()):
            script = script.push_int(int(word))
        elif word.startswith("0x") and len(word) > 2:
            script = Script(script.raw + bytes.fromhex(word[2:]))  # raw bytes, not a push
        elif len(word) >= 2 and word[0] == word[-1] == "'":
            script = script.push_data(word[1:-1].encode())
        else:
            script = Script(script.raw + bytes([_OP_NAMES[word]]))
    return script


def parse_flags(text: str) -> ScriptFlags:
    flags = ScriptFlags.NONE
    for name in filter(None, text.split(",")):
        flags |= ScriptFlags[name]
    return flags


def _opcodes(script: Script) -> set[int]:
    try:
        return {op for op, _ in script.ops()}
    except ScriptError:
        return set()  # truncated: still runnable, it fails as a bad opcode


def _runnable(sig: Script, pubkey: Script, flags: ScriptFlags) -> bool:
    """False for vectors that need verify_script, signatures or timelocks."""
    if flags & (ScriptFlags.CLEANSTACK | ScriptFlags.SIGPUSHONLY):
        return False
    if ScriptFlags.P2SH in flags and pubkey.is_p2sh:
        return False
    if ScriptFlags.WITNESS in flags and pubkey.is_witness_program:
        return False
    used = _opcodes(sig) | _opcodes(pubkey)
    if used & _SIGNATURE_OPS:
        return False
    if ScriptFlags.CHECKLOCKTIMEVERIFY in flags and OpCode.OP_CHECKLOCKTIMEVERIFY in used:
        return False
    return not (ScriptFlags.CHECKSEQUENCEVERIFY in flags and OpCode.OP_CHECKSEQUENCEVERIFY in used)


def _load() -> list:
    cases = []
    for i, row in enumerate(json.loads(VECTORS.read_text())):
        if len(row) < 4 or isinstance(row[0], list):  # comments; witness vectors
            continue
        sig, pubkey = parse_test_script(row[0]), parse_test_script(row[1])
        flags = parse_flags(row[2])
        if _runnable(sig, pubkey, flags):
            comment = row[4] if len(row) > 4 else ""
            cases.append(pytest.param(sig, pubkey, flags, row[3], id=f"{i}-{row[3]}-{comment}"))
    return cases


CASES = _load()


def test_enough_vectors_run():
    assert len(CASES) >= 880  # guards against the filter silently dropping vectors


@pytest.mark.parametrize(("sig", "pubkey", "flags", "expected"), CASES)
def test_core_script_vectors(sig, pubkey, flags, expected):
    stack: list[bytes] = []
    try:
        eval_script(stack, sig, flags)
        eval_script(stack, pubkey, flags)
        ok = bool(stack) and cast_to_bool(stack[-1])
    except ScriptError:
        ok = False
    assert ok == (expected == "OK")


@pytest.mark.parametrize(
    ("item", "expected"),
    [(b"", False), (b"\x00\x00", False), (b"\x80", False), (b"\x00\x80", False),
     (b"\x01", True), (b"\x80\x00", True), (b"\x00\x81", True)],
)  # fmt: skip
def test_cast_to_bool(item, expected):
    assert cast_to_bool(item) is expected


def test_condition_stack_tracks_nested_false_branch():
    conditions = ConditionStack()
    conditions.push(True)
    conditions.push(False)
    conditions.push(True)  # inside a false branch: still not executing
    assert not conditions.all_true
    conditions.toggle_top()
    assert not conditions.all_true
    conditions.pop()
    conditions.toggle_top()  # the false branch's ELSE
    assert conditions.all_true
    conditions.pop()
    conditions.pop()
    assert conditions.empty


def test_minimal_push_rules():
    assert check_minimal_push(b"", OpCode.OP_0)
    assert not check_minimal_push(b"\x05", 0x01)  # should be OP_5
    assert not check_minimal_push(b"\xaa" * 10, OpCode.OP_PUSHDATA1)
    assert check_minimal_push(b"\xaa" * 76, OpCode.OP_PUSHDATA1)


def test_stack_is_changed_in_place():
    stack = [b"\x02"]
    eval_script(stack, Script(bytes([OpCode.OP_3, OpCode.OP_ADD, OpCode.OP_DUP])))
    assert stack == [b"\x05", b"\x05"]
