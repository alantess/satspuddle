"""Tests for ScriptNum: minimal encoding, size limits, comparisons and arithmetic.

Typical usage example:

    uv run pytest tests/test_script_num.py
"""

import pytest

from btc.script.errors import ScriptError
from btc.script.script import ScriptNum
from btc.utils.constants import INT32_MAX, INT32_MIN, INT64_MAX, INT64_MIN

# (value, minimal encoding as hex)
ENCODINGS = [
    (0, ""),
    (1, "01"),
    (-1, "81"),
    (16, "10"),
    (127, "7f"),
    (-127, "ff"),
    (128, "8000"),  # 0x80 alone would read as negative zero
    (-128, "8080"),
    (255, "ff00"),
    (256, "0001"),
    (-256, "0081"),
    (32_767, "ff7f"),
    (32_768, "008000"),
    (INT32_MAX, "ffffff7f"),
    (INT32_MIN, "0000008080"),  # 5 bytes: too long for an arithmetic operand
    (INT64_MAX, "ffffffffffffff7f"),
    (INT64_MIN, "000000000000008080"),
]


@pytest.mark.parametrize(("value", "encoded"), ENCODINGS)
def test_to_bytes(value, encoded):
    assert ScriptNum(value).to_bytes().hex() == encoded


@pytest.mark.parametrize(("value", "encoded"), ENCODINGS)
def test_from_bytes_round_trips(value, encoded):
    raw = bytes.fromhex(encoded)
    assert ScriptNum.from_bytes(raw, required_minimal=True, max_bytes=len(raw)).value == value


@pytest.mark.parametrize(
    ("encoded", "value"),
    [
        ("00", 0),  # zero, padded
        ("80", 0),  # negative zero
        ("0080", 0),  # negative zero, padded
        ("0100", 1),
        ("0180", -1),
        ("7f00", 127),
    ],
)
def test_non_minimal_encodings(encoded, value):
    raw = bytes.fromhex(encoded)
    assert ScriptNum.from_bytes(raw, required_minimal=False).value == value
    with pytest.raises(ScriptError, match="SCRIPTNUM: non-minimally"):
        ScriptNum.from_bytes(raw, required_minimal=True)


def test_operands_are_limited_to_four_bytes_by_default():
    five = bytes.fromhex("0000000001")
    with pytest.raises(ScriptError, match="SCRIPTNUM: overflow"):
        ScriptNum.from_bytes(five, required_minimal=False)
    # OP_CHECKLOCKTIMEVERIFY and OP_CHECKSEQUENCEVERIFY allow 5 bytes.
    assert ScriptNum.from_bytes(five, required_minimal=True, max_bytes=5).value == 2**32


@pytest.mark.parametrize("value", [INT64_MAX + 1, INT64_MIN - 1])
def test_value_must_fit_int64(value):
    with pytest.raises(OverflowError):
        ScriptNum(value)


@pytest.mark.parametrize(
    ("value", "clamped"),
    [(0, 0), (-5, -5), (INT32_MAX + 1, INT32_MAX), (INT32_MIN - 1, INT32_MIN)],
)
def test_clamp_to_int32(value, clamped):
    assert ScriptNum(value).clamp() == clamped


def test_comparisons_with_script_nums_and_ints():
    a, b = ScriptNum(3), ScriptNum(5)
    assert a < b and a <= b and b > a and b >= a and a != b
    assert a == ScriptNum(3) and a == 3 and 3 == a
    assert a < 4 and a <= 3 and a > 2 and a >= 3
    assert 4 > a and 2 < a  # int on the left uses the reflected comparison
    assert max(a, b) is b and min(a, b) is a  # OP_MAX, OP_MIN


def test_equal_values_hash_alike():
    assert hash(ScriptNum(7)) == hash(7)
    assert len({ScriptNum(7), ScriptNum(7), 7}) == 1


def test_arithmetic_returns_script_nums():
    a = ScriptNum(10)
    assert a + ScriptNum(5) == ScriptNum(15)
    assert a + 5 == 15 and 5 + a == 15
    assert a - 3 == 7 and 3 - a == -7
    assert -a == -10
    assert (-a).__neg__() == a
    assert ScriptNum(0b1100) & 0b1010 == 0b1000 and 0b1010 & ScriptNum(0b1100) == 0b1000
    for result in (a + 1, 1 + a, a - 1, 1 - a, -a, a & 1, 1 & a):
        assert isinstance(result, ScriptNum)


def test_in_place_operators_rebind():
    n = ScriptNum(1)
    n += 1
    n -= 5
    assert n == ScriptNum(-3)


def test_results_can_outgrow_four_bytes():
    big = ScriptNum(INT32_MAX) + INT32_MAX
    assert big == 2 * INT32_MAX
    assert len(big.to_bytes()) == 5


@pytest.mark.parametrize(
    "op",
    [
        lambda: ScriptNum(INT64_MAX) + 1,
        lambda: ScriptNum(INT64_MIN) - 1,
        lambda: -ScriptNum(INT64_MIN),
    ],
)
def test_overflowing_int64_raises(op):
    with pytest.raises(OverflowError):
        op()


def test_truthiness_is_nonzero():
    assert not ScriptNum(0)
    assert ScriptNum(-1) and ScriptNum(1)


@pytest.mark.parametrize("other", [1.0, "1", b"\x01", None])
def test_other_operand_types_are_rejected(other):
    n = ScriptNum(1)
    assert n != other
    for op in (
        lambda: n + other,
        lambda: other + n,
        lambda: n - other,
        lambda: n & other,
        lambda: n < other,
    ):
        with pytest.raises(TypeError):
            op()
