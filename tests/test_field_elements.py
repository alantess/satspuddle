"""Tests for finite field elements, over F_31 unless stated otherwise.

Typical usage example:

    uv run pytest tests/test_field_elements.py
"""

import pytest

from btc.ecc.field_element import FieldElement

PRIME = 31


def fe(num: int) -> FieldElement:
    return FieldElement(num, PRIME)


# --- construction ------------------------------------------------------------


@pytest.mark.parametrize("num, prime", [(1, 2), (0, 31), (30, 31)])
def test_init_valid(num, prime):
    FieldElement(num, prime)


@pytest.mark.parametrize("num, prime", [(31, 31), (32, 31), (-1, 31)])
def test_init_out_of_field_raises(num, prime):
    with pytest.raises(ValueError):
        FieldElement(num, prime)


# --- equality ----------------------------------------------------------------


def test_eq_and_ne():
    a, b, c = fe(2), fe(2), fe(15)
    assert a == b
    assert a != c
    assert not a != b  # noqa: SIM202 -- exercises __ne__


def test_ne_different_primes():
    assert FieldElement(2, 31) != FieldElement(2, 37)


# --- arithmetic --------------------------------------------------------------


@pytest.mark.parametrize("a, b, expected", [(2, 15, 17), (17, 21, 7)])
def test_add(a, b, expected):
    assert fe(a) + fe(b) == fe(expected)


@pytest.mark.parametrize("a, b, expected", [(29, 4, 25), (15, 30, 16)])
def test_sub(a, b, expected):
    assert fe(a) - fe(b) == fe(expected)


@pytest.mark.parametrize("a, b, expected", [(24, 19, 22)])
def test_mul(a, b, expected):
    assert fe(a) * fe(b) == fe(expected)


def test_rmul():
    a = fe(24)
    assert 2 * a == a + a


@pytest.mark.parametrize("a, exponent, expected", [(17, 3, 15), (17, -3, 29)])
def test_pow(a, exponent, expected):
    assert fe(a) ** exponent == fe(expected)


@pytest.mark.parametrize(
    "a, exponent, b, expected",
    [
        (5, 5, 18, 16),
        (4, -4, 11, 13),
    ],
)
def test_pow_then_mul(a, exponent, b, expected):
    assert fe(a) ** exponent * fe(b) == fe(expected)


@pytest.mark.parametrize("a, b, expected", [(3, 24, 4)])
def test_div(a, b, expected):
    assert fe(a) / fe(b) == fe(expected)


@pytest.mark.parametrize("op", ["__add__", "__sub__", "__mul__", "__truediv__"])
def test_ops_on_different_primes_raise(op):
    with pytest.raises(ValueError):
        getattr(FieldElement(2, 31), op)(FieldElement(2, 37))


def test_neg():
    assert -fe(5) == fe(26)
    assert -fe(0) == fe(0)


def test_div_by_zero_raises():
    with pytest.raises(ZeroDivisionError):
        fe(3) / fe(0)


def test_pow_of_zero():
    assert fe(0) ** 0 == fe(1)
    assert fe(0) ** (PRIME - 1) == fe(0)
    with pytest.raises(ZeroDivisionError):
        fe(0) ** -1
