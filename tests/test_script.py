"""Tests for Script: construction, building pushes and reading opcodes.

Typical usage example:

    uv run pytest tests/test_script.py
"""

import pytest

from btc.script.constants import OpCode
from btc.script.script import Script, ScriptError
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
    with pytest.raises(ScriptError, match="bad opcode"):
        next(ops)
