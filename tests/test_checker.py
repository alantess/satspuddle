"""Tests for signature and lock time checking against a real spending transaction.

Spends are signed here with our own keys, then run through verify_script with a
TransactionSignatureChecker: P2PKH, P2SH multisig, hybrid keys, CHECKLOCKTIMEVERIFY and
CHECKSEQUENCEVERIFY, plus the encoding rules for signatures and keys.

Typical usage example:

    uv run pytest tests/test_checker.py
"""

from dataclasses import replace

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, utils
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from btc.ecc.constants import N
from btc.ecc.signature import Signature
from btc.hash.hashes import hash160
from btc.script.checker import SignatureChecker
from btc.script.constants import OpCode
from btc.script.errors import ScriptError, ScriptErrorCode
from btc.script.flags import MANDATORY_FLAGS, STANDARD_FLAGS, ScriptFlags, SigVersion
from btc.script.interpreter import eval_script, verify_script
from btc.script.script import Script
from btc.script.sigencoding import check_pubkey_encoding, check_signature_encoding
from btc.tx.checker import TransactionSignatureChecker
from btc.tx.constants import (
    SEQUENCE_FINAL,
    SEQUENCE_LOCKTIME_DISABLE_FLAG,
    SEQUENCE_LOCKTIME_TYPE_FLAG,
    SIGHASH_ALL,
)
from btc.tx.sighash import legacy_sighash
from btc.tx.transaction import Outpoint, Transaction, TxIn, TxOut
from btc.tx.verify import verify_input

type Key = ec.EllipticCurvePrivateKey

KEYS = [ec.derive_private_key(secret, ec.SECP256K1()) for secret in (0xA11CE, 0xB0B, 0xCA401)]
AMOUNT = 10_000
_PREHASHED = ec.ECDSA(utils.Prehashed(hashes.SHA256()))


def sec(key: Key, compressed: bool = True) -> bytes:
    """key's public key, SEC1-encoded."""
    form = PublicFormat.CompressedPoint if compressed else PublicFormat.UncompressedPoint
    return key.public_key().public_bytes(Encoding.X962, form)


def ecdsa_sign(key: Key, digest: bytes) -> Signature:
    """Sign a 32-byte digest, with S made low as standard signatures must be."""
    r, s = utils.decode_dss_signature(key.sign(digest, _PREHASHED))
    return Signature(r, min(s, N - s))


def spend(*, version=1, sequence=SEQUENCE_FINAL, locktime=0) -> Transaction:
    """A one-input transaction spending some earlier output, with an empty script_sig."""
    tx_in = TxIn(Outpoint(b"\x11" * 32, 0), Script(), sequence)
    return Transaction(version, (tx_in,), (TxOut(AMOUNT - 1_000, Script(b"\x51")),), locktime)


def with_script_sig(tx: Transaction, script_sig: Script) -> Transaction:
    return replace(tx, inputs=(replace(tx.inputs[0], script_sig=script_sig),))


def sign(key: Key, tx: Transaction, script_code: Script) -> bytes:
    """Sign input 0 of tx over script_code: DER plus the SIGHASH_ALL byte."""
    digest = legacy_sighash(tx, 0, script_code, SIGHASH_ALL)
    return ecdsa_sign(key, digest).der() + bytes([SIGHASH_ALL])


def result(tx: Transaction, script_pubkey: Script, flags: ScriptFlags) -> str:
    """Run input 0 of tx against script_pubkey: "OK" or the error code's name."""
    tx_in = tx.inputs[0]
    assert isinstance(tx_in, TxIn)
    checker = TransactionSignatureChecker(tx, 0, AMOUNT)
    try:
        verify_script(tx_in.script_sig, script_pubkey, tx_in.witness, flags, checker)
    except ScriptError as e:
        return e.code.name
    return "OK"


def pushes(*items: bytes) -> Script:
    script = Script()
    for item in items:
        script = script.push_data(item)
    return script


# --- signatures ------------------------------------------------------------------------


def test_p2pkh_spend():
    key = KEYS[0]
    script_pubkey = Script.p2pkh(hash160(sec(key)))
    unsigned = spend()
    tx = with_script_sig(unsigned, pushes(sign(key, unsigned, script_pubkey), sec(key)))
    assert verify_input(tx, 0, TxOut(AMOUNT, script_pubkey), STANDARD_FLAGS)

    other_output = replace(tx, outputs=(TxOut(AMOUNT, Script(b"\x51")),))  # signed for less
    assert result(other_output, script_pubkey, MANDATORY_FLAGS) == "EVAL_FALSE"
    assert result(other_output, script_pubkey, STANDARD_FLAGS) == "SIG_NULLFAIL"


def test_p2sh_multisig_needs_signatures_in_key_order():
    redeem_script = Script.p2ms(2, [sec(key) for key in KEYS])
    script_pubkey = Script.p2sh(redeem_script)
    unsigned = spend()
    first, last = (sign(KEYS[i], unsigned, redeem_script) for i in (0, 2))

    def with_sigs(dummy: bytes, *sigs: bytes) -> Transaction:
        # CHECKMULTISIG pops one extra item, the "dummy" (BIP 147: must be empty).
        return with_script_sig(unsigned, pushes(dummy, *sigs, redeem_script.raw))

    assert result(with_sigs(b"", first, last), script_pubkey, STANDARD_FLAGS) == "OK"
    assert result(with_sigs(b"", last, first), script_pubkey, MANDATORY_FLAGS) == "EVAL_FALSE"
    assert result(with_sigs(b"\x01", first, last), script_pubkey, MANDATORY_FLAGS) == (
        "SIG_NULLDUMMY"
    )
    assert result(with_sigs(b"\x01", first, last), script_pubkey, ScriptFlags.P2SH) == "OK"


def _hybrid(key: Key, parity: int) -> bytes:
    """Uncompressed, but with y's parity in the prefix: 06 for even, 07 for odd."""
    return bytes([0x06 | parity]) + sec(key, compressed=False)[1:]


def test_hybrid_keys_verify_until_strictenc():
    key = KEYS[1]
    y_parity = sec(key, compressed=False)[-1] & 1
    for parity, expected in ((y_parity, "OK"), (y_parity ^ 1, "EVAL_FALSE")):
        script_pubkey = pushes(_hybrid(key, parity)).push_opcode(OpCode.OP_CHECKSIG)
        unsigned = spend()
        tx = with_script_sig(unsigned, pushes(sign(key, unsigned, script_pubkey)))
        assert result(tx, script_pubkey, MANDATORY_FLAGS) == expected  # wrong parity: invalid
        assert result(tx, script_pubkey, STANDARD_FLAGS) == "PUBKEYTYPE"


def test_without_a_transaction_signatures_fail():
    key = KEYS[0]
    sig = ecdsa_sign(key, bytes(31) + b"\x01").der() + bytes([SIGHASH_ALL])
    stack = [sig, sec(key)]
    eval_script(stack, Script(bytes([OpCode.OP_CHECKSIG])))
    assert stack == [b""]
    assert not SignatureChecker().check_lock_time(0)


def test_segwit_signature_hashes_are_not_written_yet():
    checker = TransactionSignatureChecker(spend(), 0, AMOUNT)
    with pytest.raises(NotImplementedError, match="BIP 143"):
        checker.check_ecdsa_signature(b"\x30", sec(KEYS[0]), Script(), SigVersion.WITNESS_V0)


# --- encoding rules --------------------------------------------------------------------

SIG = ecdsa_sign(KEYS[0], (12345).to_bytes(32, "big"))


def _rule(sig: bytes, flags: ScriptFlags) -> str:
    try:
        check_signature_encoding(sig, flags)
    except ScriptError as e:
        return e.code.name
    return "OK"


@pytest.mark.parametrize(
    ("sig", "flags", "expected"),
    [
        (b"", STANDARD_FLAGS, "OK"),  # an empty signature is how a check fails on purpose
        (SIG.der() + b"\x01", STANDARD_FLAGS, "OK"),
        (Signature(SIG.r, N - SIG.s).der() + b"\x01", STANDARD_FLAGS, "SIG_HIGH_S"),
        (Signature(SIG.r, N - SIG.s).der() + b"\x01", MANDATORY_FLAGS, "OK"),
        (SIG.der() + b"\x04", STANDARD_FLAGS, "SIG_HASHTYPE"),  # not ALL, NONE or SINGLE
        (SIG.der() + b"\x81", STANDARD_FLAGS, "OK"),  # ALL | ANYONECANPAY
        (bytes.fromhex("30080202000102020001") + b"\x01", MANDATORY_FLAGS, "SIG_DER"),
        (bytes.fromhex("30080202000102020001") + b"\x01", ScriptFlags.NONE, "OK"),
    ],
    ids=["empty", "strict", "high S", "high S, consensus", "hash type", "anyonecanpay",
         "padded", "padded, before BIP 66"],
)  # fmt: skip
def test_signature_encoding_rules(sig, flags, expected):
    assert _rule(sig, flags) == expected


def test_pubkey_encoding_rules():
    uncompressed = sec(KEYS[0], compressed=False)
    check_pubkey_encoding(uncompressed, STANDARD_FLAGS, SigVersion.BASE)
    with pytest.raises(ScriptError) as excinfo:
        check_pubkey_encoding(uncompressed, STANDARD_FLAGS, SigVersion.WITNESS_V0)
    assert excinfo.value.code is ScriptErrorCode.WITNESS_PUBKEYTYPE
    with pytest.raises(ScriptError) as excinfo:
        check_pubkey_encoding(b"\x05" + bytes(32), STANDARD_FLAGS, SigVersion.BASE)
    assert excinfo.value.code is ScriptErrorCode.PUBKEYTYPE


# --- lock times ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("operand", "locktime", "sequence", "ok"),
    [
        (100, 100, 0, True),
        (100, 99, 0, False),  # block 100 not reached yet
        (100, 500_000_000, 0, False),  # a height can't be compared with a time
        (500_000_000, 500_000_001, 0, True),
        (100, 200, SEQUENCE_FINAL, False),  # a final input turns lock time off
    ],
)
def test_check_lock_time(operand, locktime, sequence, ok):
    checker = TransactionSignatureChecker(spend(sequence=sequence, locktime=locktime), 0, AMOUNT)
    assert checker.check_lock_time(operand) is ok


TIME = SEQUENCE_LOCKTIME_TYPE_FLAG  # relative lock time in 512-second units


@pytest.mark.parametrize(
    ("operand", "version", "sequence", "ok"),
    [
        (10, 2, 10, True),
        (10, 2, 9, False),  # 10 blocks not reached yet
        (10, 1, 10, False),  # relative lock times need version 2 (BIP 68)
        (10, -1, 10, True),  # version 0xffffffff: compared unsigned
        (10, 2, 10 | SEQUENCE_LOCKTIME_DISABLE_FLAG, False),  # the input has none
        (10 | TIME, 2, 10, False),  # time can't be compared with blocks
        (10 | TIME, 2, 20 | TIME, True),
        (0x1_0000 | 10, 2, 10, True),  # bits BIP 68 doesn't use are ignored
    ],
)
def test_check_sequence(operand, version, sequence, ok):
    checker = TransactionSignatureChecker(spend(version=version, sequence=sequence), 0, AMOUNT)
    assert checker.check_sequence(operand) is ok


def _locked(operand: int, opcode: OpCode) -> Script:
    return Script().push_int(operand).push_opcode(opcode).push_opcode(OpCode.OP_DROP).push_int(1)


def test_checklocktimeverify_in_a_script():
    script_pubkey = _locked(100, OpCode.OP_CHECKLOCKTIMEVERIFY)
    assert result(spend(sequence=0, locktime=100), script_pubkey, MANDATORY_FLAGS) == "OK"
    too_early = spend(sequence=0, locktime=99)
    assert result(too_early, script_pubkey, MANDATORY_FLAGS) == "UNSATISFIED_LOCKTIME"
    assert result(too_early, script_pubkey, ScriptFlags.P2SH) == "OK"  # before BIP 65: NOP2
    negative = _locked(-1, OpCode.OP_CHECKLOCKTIMEVERIFY)
    assert result(too_early, negative, MANDATORY_FLAGS) == "NEGATIVE_LOCKTIME"


def test_checksequenceverify_in_a_script():
    script_pubkey = _locked(10, OpCode.OP_CHECKSEQUENCEVERIFY)
    assert result(spend(version=2, sequence=10), script_pubkey, MANDATORY_FLAGS) == "OK"
    assert result(spend(version=1, sequence=10), script_pubkey, MANDATORY_FLAGS) == (
        "UNSATISFIED_LOCKTIME"
    )
    # An operand with the disable flag is a NOP, kept for future soft forks.
    reserved = _locked(SEQUENCE_LOCKTIME_DISABLE_FLAG, OpCode.OP_CHECKSEQUENCEVERIFY)
    assert result(spend(version=1), reserved, MANDATORY_FLAGS) == "OK"
