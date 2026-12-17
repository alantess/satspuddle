"""Tests for the script interpreter, using Bitcoin Core's script_tests.json.

tests/data/script_tests.json is Core's file from v31.1 (src/test/data, MIT licence).
Each vector is run as Core's DoTest runs it: script_pubkey goes in the output of a
crediting transaction, script_sig and the witness in the input of a transaction
spending it, and verify_script must return OK or raise Core's exact error code.
Vectors that reach a witness program need SegWit, not written yet: they are left out
by rule, not skipped, and the count is checked.

Typical usage example:

    uv run pytest tests/test_interpreter.py
"""

import json
from functools import reduce
from operator import or_
from pathlib import Path

import pytest

from btc.script.checker import SignatureChecker
from btc.script.constants import OpCode
from btc.script.errors import ScriptError, ScriptErrorCode
from btc.script.flags import ScriptFlags
from btc.script.interpreter import check_minimal_push, eval_script, verify_script
from btc.script.ops import ConditionStack, cast_to_bool
from btc.script.script import Script, ScriptWitness, get_op_name
from btc.tx.checker import TransactionSignatureChecker
from btc.tx.transaction import CoinbaseInput, Outpoint, Transaction, TxIn, TxOut
from btc.utils.helpers import btc_to_sats

VECTORS = Path(__file__).parent / "data" / "script_tests.json"
ALL_FLAGS = reduce(or_, ScriptFlags)

# The vectors name errors as Core's test table does: the enum name, but for this one.
_VECTOR_NAMES = {ScriptErrorCode.SIG_NULLFAIL: "NULLFAIL"}

# Core's ParseOpCode accepts OP_RESERVED and OP_NOP and above, with or without "OP_".
_OP_NAMES = {
    name: op
    for op in range(OpCode.OP_NOP, OpCode.OP_CHECKSIGADD + 1)
    for name in (get_op_name(op), get_op_name(op).removeprefix("OP_"))
} | {"OP_RESERVED": OpCode.OP_RESERVED, "RESERVED": OpCode.OP_RESERVED}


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


def _last_push(script: Script) -> bytes | None:
    """The data of a push-only script's last push: what P2SH runs as the redeem script."""
    if not script.is_push_only:
        return None
    pushes = [data for _, data in script.ops()]
    return pushes[-1] if pushes else None


def _needs_segwit(sig: Script, pubkey: Script, flags: ScriptFlags) -> bool:
    """True if verify_script could reach a witness program: SegWit isn't written yet."""
    if ScriptFlags.WITNESS not in flags:
        return False
    if pubkey.is_witness_program:
        return True
    redeem_script = _last_push(sig) if ScriptFlags.P2SH in flags and pubkey.is_p2sh else None
    return redeem_script is not None and Script(redeem_script).is_witness_program


def _load() -> list:
    cases = []
    for i, row in enumerate(json.loads(VECTORS.read_text())):
        witness, amount = ScriptWitness(), 0
        if isinstance(row[0], list):  # [[witness item, ..., amount in BTC], script_sig, ...]
            *items, btc = row[0]
            if any(item.startswith("#") for item in items):
                continue  # Taproot, with #SCRIPT#/#CONTROLBLOCK# placeholders: needs SegWit
            witness = ScriptWitness(tuple(bytes.fromhex(item) for item in items))
            amount = btc_to_sats(btc)
            row = row[1:]
        if len(row) < 4:  # a comment
            continue
        sig, pubkey, flags = (
            parse_test_script(row[0]),
            parse_test_script(row[1]),
            parse_flags(row[2]),
        )
        if ScriptFlags.CLEANSTACK in flags:
            flags |= (
                ScriptFlags.P2SH | ScriptFlags.WITNESS
            )  # as Core's DoTest: CLEANSTACK needs both
        if not _needs_segwit(sig, pubkey, flags):
            comment = row[4] if len(row) > 4 else ""
            param = (sig, pubkey, witness, amount, flags, row[3])
            cases.append(pytest.param(*param, id=f"{i}-{row[3]}-{comment}"))
    return cases


CASES = _load()


def spending_checker(
    sig: Script, pubkey: Script, witness: ScriptWitness, amount: int
) -> TransactionSignatureChecker:
    """Core's BuildCreditingTransaction and BuildSpendingTransaction, as a checker."""
    coinbase = CoinbaseInput(b"\x00\x00")  # pushes 0 and 0
    credit = Transaction(1, (coinbase,), (TxOut(amount, pubkey),), locktime=0)
    spend_input = TxIn(Outpoint(credit.hash()[::-1], 0), sig, witness=witness)
    spend = Transaction(1, (spend_input,), (TxOut(amount, Script()),), locktime=0)
    return TransactionSignatureChecker(spend, 0, amount)


def run_vector(sig, pubkey, witness, amount, flags) -> ScriptErrorCode:
    try:
        verify_script(sig, pubkey, witness, flags, spending_checker(sig, pubkey, witness, amount))
    except ScriptError as e:
        return e.code
    return ScriptErrorCode.OK


def test_enough_vectors_run():
    assert len(CASES) >= 1110  # guards against the filter silently dropping vectors


@pytest.mark.parametrize(("sig", "pubkey", "witness", "amount", "flags", "expected"), CASES)
def test_core_script_vectors(sig, pubkey, witness, amount, flags, expected):
    code = run_vector(sig, pubkey, witness, amount, flags)
    assert _VECTOR_NAMES.get(code, code.name) == expected


def _flipped_cases() -> list:
    """Each vector with its flags flipped the safe way: all off if it passes, all on if not."""
    cases = []
    for case in CASES:
        sig, pubkey, witness, amount, _, expected = case.values
        flags = ScriptFlags.NONE if expected == "OK" else ALL_FLAGS
        if not _needs_segwit(sig, pubkey, flags):
            cases.append(pytest.param(sig, pubkey, witness, amount, flags, expected, id=case.id))
    return cases


@pytest.mark.parametrize(
    ("sig", "pubkey", "witness", "amount", "flags", "expected"), _flipped_cases()
)
def test_flags_only_add_rules(sig, pubkey, witness, amount, flags, expected):
    # Soft forks only tighten the rules: a spend valid under some flags stays valid with
    # fewer, and an invalid one stays invalid with more (as Core's DoTest checks).
    passed = run_vector(sig, pubkey, witness, amount, flags) is ScriptErrorCode.OK
    assert passed == (expected == "OK")


@pytest.mark.parametrize(
    "flags", [ScriptFlags.WITNESS, ScriptFlags.CLEANSTACK | ScriptFlags.P2SH], ids=str
)
def test_verify_script_rejects_flags_that_break_soft_forks(flags):
    # WITNESS without P2SH, or CLEANSTACK without both: turning the missing flag on later
    # could make a valid spend invalid, so no network could have run with these.
    with pytest.raises(ValueError, match="needs P2SH"):
        verify_script(Script(), Script(b"\x51"), ScriptWitness(), flags, SignatureChecker())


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


def test_error_codes_match_core():
    assert ScriptErrorCode.OK == 0
    assert ScriptErrorCode.EVAL_FALSE == 2
    assert ScriptErrorCode.SIG_FINDANDDELETE == 54  # Core's last code before ERROR_COUNT
    err = ScriptError(ScriptErrorCode.EQUALVERIFY)
    assert str(err) == "EQUALVERIFY: Script failed an OP_EQUALVERIFY operation"
    assert str(ScriptError(ScriptErrorCode.PUSH_SIZE, "600 bytes")) == "PUSH_SIZE: 600 bytes"
