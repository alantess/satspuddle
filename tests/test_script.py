"""Tests for Script: construction, building pushes and reading opcodes.

Typical usage example:

    uv run pytest tests/test_script.py
"""

import hashlib
import io

import pytest

from btc.script.constants import OpCode
from btc.script.errors import ScriptError, ScriptErrorCode
from btc.script.script import Script, ScriptWitness
from btc.utils.constants import UINT32_MAX


def test_defaults_to_empty():
    assert Script().raw == b""


@pytest.mark.parametrize("raw", [bytearray(b"\x51\x52"), memoryview(b"\x51\x52")])
def test_bytes_like_input_is_stored_as_bytes(raw):
    script = Script(raw)
    assert type(script.raw) is bytes
    assert script.raw == b"\x51\x52"


@pytest.mark.parametrize("raw", ["5152", [0x51, 0x52], 0x51, None])
def test_non_bytes_input_is_rejected(raw):
    with pytest.raises(TypeError, match="script must be bytes"):
        Script(raw)


def test_scripts_are_immutable_and_compare_by_bytes():
    script = Script(b"\x51")
    assert script == Script(bytearray(b"\x51"))  # pyright: ignore[reportArgumentType]
    with pytest.raises(AttributeError):
        script.raw = b""  # type: ignore[misc]


# (push size, expected prefix): each size uses the shortest form that fits it.
DATA_SIZES = [
    (0, "00"),
    (1, "01"),
    (75, "4b"),  # largest direct push
    (76, "4c4c"),  # OP_PUSHDATA1 from here
    (255, "4cff"),
    (256, "4d0001"),  # OP_PUSHDATA2, little-endian
    (520, "4d0802"),  # MAX_SCRIPT_ELEMENT_SIZE
    (0xFFFF, "4dffff"),
    (0x10000, "4e00000100"),  # OP_PUSHDATA4
    (UINT32_MAX, "4effffffff"),
]


@pytest.mark.parametrize(("size", "prefix"), DATA_SIZES)
def test_append_data_size(size, prefix):
    assert Script()._append_data_size(size).raw.hex() == prefix


def test_append_data_size_opcodes():
    assert Script()._append_data_size(76).raw[0] == OpCode.OP_PUSHDATA1
    assert Script()._append_data_size(256).raw[0] == OpCode.OP_PUSHDATA2
    assert Script()._append_data_size(0x10000).raw[0] == OpCode.OP_PUSHDATA4


@pytest.mark.parametrize("size", [-1, UINT32_MAX + 1])
def test_append_data_size_must_fit_uint32(size):
    with pytest.raises(ValueError, match="push size"):
        Script()._append_data_size(size)


def test_append_data_adds_bytes_as_is():
    assert Script(b"\x76")._append_data(b"\xa9").raw == b"\x76\xa9"
    assert Script()._append_data(bytearray(b"\x01\x02")).raw == b"\x01\x02"


def test_appends_return_new_scripts():
    script = Script(b"\x76")
    assert script._append_data(b"\xa9") is not script
    assert script.raw == b"\x76"


def test_size_then_data_is_a_push():
    pubkey_hash = bytes(range(20))
    script = Script()._append_data_size(len(pubkey_hash))._append_data(pubkey_hash)
    assert script.raw == b"\x14" + pubkey_hash

    big = bytes(300)
    script = Script()._append_data_size(len(big))._append_data(big)
    assert script.raw == b"\x4d\x2c\x01" + big


def test_ops_yields_opcodes_and_push_data_in_order():
    h = bytes(range(20))
    assert list(Script.p2pkh(h).ops()) == [
        (OpCode.OP_DUP, b""),
        (OpCode.OP_HASH160, b""),
        (20, h),
        (OpCode.OP_EQUALVERIFY, b""),
        (OpCode.OP_CHECKSIG, b""),
    ]


def test_ops_reads_every_push_form():
    script = Script(
        b"\x00" + b"\x02ab" + b"\x4c\x01c" + b"\x4d\x01\x00d" + b"\x4e\x01\x00\x00\x00e"
    )
    assert list(script.ops()) == [
        (OpCode.OP_0, b""),
        (2, b"ab"),
        (OpCode.OP_PUSHDATA1, b"c"),
        (OpCode.OP_PUSHDATA2, b"d"),
        (OpCode.OP_PUSHDATA4, b"e"),
    ]


def test_ops_of_empty_script():
    assert list(Script().ops()) == []


@pytest.mark.parametrize("raw", [b"\x76\x05ab", b"\x76\x4c", b"\x76\x4d\x01"])
def test_ops_raises_at_a_truncated_push_after_the_ops_before_it(raw):
    ops = Script(raw).ops()
    assert next(ops) == (OpCode.OP_DUP, b"")
    with pytest.raises(ScriptError, match="BAD_OPCODE") as exc:
        next(ops)
    assert exc.value.code is ScriptErrorCode.BAD_OPCODE


PK = bytes.fromhex("02" + "11" * 32)


def test_p2ms_builds_m_keys_n_checkmultisig():
    script = Script.p2ms(2, [PK, PK, PK])
    assert script.raw == (
        bytes([OpCode.OP_2]) + (b"\x21" + PK) * 3 + bytes([OpCode.OP_3, OpCode.OP_CHECKMULTISIG])
    )


@pytest.mark.parametrize(
    ("required", "pubkeys", "match"),
    [(0, [PK], "required"), (2, [PK], "required"), (1, [], "keys"),
     (1, [PK] * 21, "keys"), (1, [b"\x11" * 20], "33 or 65")],
)  # fmt: skip
def test_p2ms_rejects_bad_arguments(required, pubkeys, match):
    with pytest.raises(ValueError, match=match):
        Script.p2ms(required, pubkeys)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (b"\x00\x14" + bytes(20), (0, bytes(20))),  # P2WPKH
        (b"\x51\x20" + bytes(32), (1, bytes(32))),  # P2TR
        (b"\x51\x02\x4e\x73", (1, b"\x4e\x73")),  # P2A
        (b"\x60\x28" + bytes(40), (16, bytes(40))),  # v16, longest program
        (b"\x00\x01\x00", None),  # program too short
        (b"\x00\x14" + bytes(21), None),  # trailing byte
        (b"\x4f\x02\x00\x00", None),  # OP_1NEGATE isn't a version
    ],
)
def test_witness_program(raw, expected):
    assert Script(raw).witness_program == expected


def test_is_push_only():
    assert Script(b"\x00\x51\x50").is_push_only  # OP_RESERVED counts, as in Core
    assert not Script(b"\x02\x01").is_push_only


def test_segwit_templates():
    assert Script.p2wpkh(b"\xaa" * 20).raw == b"\x00\x14" + b"\xaa" * 20
    assert Script.p2tr(b"\xbb" * 32).raw == b"\x51\x20" + b"\xbb" * 32
    witness_script = Script.p2ms(1, [PK])
    p2wsh = Script.p2wsh(witness_script)
    assert p2wsh.is_pay_to_witness_script_hash
    assert p2wsh.witness_program == (0, hashlib.sha256(witness_script.raw).digest())


@pytest.mark.parametrize(
    ("build", "size"), [(Script.p2wpkh, 20), (Script.p2tr, 32), (Script.p2pkh, 20)]
)
def test_segwit_templates_reject_wrong_size(build, size):
    with pytest.raises(ValueError, match=f"must be {size} bytes, got {size + 1}"):
        build(bytes(size + 1))


def test_script_witness_round_trips_and_reads_like_a_sequence():
    witness = ScriptWitness([b"\x30" * 71, bytearray(b"\x02" * 33), b""])  # pyright: ignore[reportArgumentType]
    assert witness.serialize().hex().startswith("0347" + "30" * 71 + "21")
    assert ScriptWitness.parse(io.BytesIO(witness.serialize())) == witness
    assert len(witness) == 3 and witness[-1] == b"" and type(witness[1]) is bytes
    assert not ScriptWitness() and ScriptWitness().is_null
    assert repr(ScriptWitness((b"\xab", b"\xcd"))) == "ScriptWitness(ab, cd)"


def test_script_witness_rejects_non_bytes_and_truncation():
    with pytest.raises(TypeError, match="witness items must be bytes"):
        ScriptWitness(["ab"])  # pyright: ignore[reportArgumentType]
    with pytest.raises(ValueError, match="witness item truncated"):
        ScriptWitness.parse(io.BytesIO(b"\x01\x05ab"))


# Core's script_FindAndDelete cases (script_tests.cpp), as hex.
@pytest.mark.parametrize(
    ("script", "pattern", "expected", "count"),
    [
        ("5152", "", "5152", 0),  # deleting nothing changes nothing
        ("515253", "52", "5153", 1),
        ("535153535453", "53", "5154", 4),
        ("0302ff03", "0302ff03", "", 1),
        ("0302ff030302ff03", "0302ff03", "", 2),
        ("0302ff030302ff03", "02", "0302ff030302ff03", 0),  # only where an opcode starts
        ("0302ff030302ff03", "ff", "0302ff030302ff03", 0),
        ("0302ff030302ff03", "03", "02ff0302ff03", 2),  # strips the push prefixes: odd but true
        ("02feed5169", "feed51", "02feed5169", 0),  # not inside a push
        ("02feed5169", "02feed51", "69", 1),  # across opcodes
        ("516902feed5169", "feed51", "516902feed5169", 0),
        ("516902feed5169", "02feed51", "516969", 1),
        ("00005151", "0051", "0051", 1),  # one pass: what's left isn't searched again
        ("000051005151", "0051", "0051", 2),
        ("0003feed", "03feed", "00", 1),  # a truncated push can be removed
        ("0003feed", "00", "03feed", 1),
    ],
)
def test_find_and_delete_matches_core(script, pattern, expected, count):
    pattern_script = Script(bytes.fromhex(pattern))
    result, found = Script(bytes.fromhex(script)).find_and_delete(pattern_script)
    assert (result.raw.hex(), found) == (expected, count)
