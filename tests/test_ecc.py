"""Tests for elliptic curve points over finite fields.

Most use y^2 = x^3 + 7 over F_223 (same shape as secp256k1, small enough to check
by hand); the last ones run on secp256k1 itself.

Typical usage example:

    uv run pytest tests/test_ecc.py
"""

import pytest

from btc.ecc.field_element import FieldElement
from btc.ecc.point import Point

PRIME = 223
A = FieldElement(0, PRIME)
B = FieldElement(7, PRIME)
INF = Point(None, None, A, B)


def pt(x: int | None, y: int | None) -> Point:
    """Build a point on y^2 = x^3 + 7 over F_223 (None, None -> infinity)."""
    if x is None or y is None:
        return Point(None, None, A, B)
    return Point(FieldElement(x, PRIME), FieldElement(y, PRIME), A, B)


# --- on curve ----------------------------------------------------------------


@pytest.mark.parametrize("x, y", [(192, 105), (17, 56), (1, 193)])
def test_on_curve_valid(x, y):
    pt(x, y)


@pytest.mark.parametrize("x, y", [(200, 119), (42, 99)])
def test_on_curve_invalid(x, y):
    with pytest.raises(ValueError):
        pt(x, y)


# --- addition ----------------------------------------------------------------


@pytest.mark.parametrize(
    "x1, y1, x2, y2, x3, y3",
    [
        (192, 105, 17, 56, 170, 142),
        (47, 71, 117, 141, 60, 139),
        (143, 98, 76, 66, 47, 71),
    ],
)
def test_add(x1, y1, x2, y2, x3, y3):
    assert pt(x1, y1) + pt(x2, y2) == pt(x3, y3)


@pytest.mark.parametrize(
    "x1, y1, x2, y2",
    [
        (192, 105, 17, 56),
        (47, 71, 117, 141),
        (143, 98, 76, 66),
    ],
)
def test_add_commutative(x1, y1, x2, y2):
    p, q = pt(x1, y1), pt(x2, y2)
    assert p + q == q + p


def test_add_associative():
    p, q, r = pt(192, 105), pt(17, 56), pt(47, 71)
    assert (p + q) + r == p + (q + r)


@pytest.mark.parametrize("x, y", [(192, 105), (17, 56), (47, 71)])
def test_add_identity(x, y):
    p = pt(x, y)
    assert INF + p == p
    assert p + INF == p
    assert INF + INF == INF


@pytest.mark.parametrize("x, y", [(192, 105), (17, 56), (47, 71)])
def test_add_inverse_is_infinity(x, y):
    # -P = (x, -y) = (x, p - y)
    assert pt(x, y) + pt(x, PRIME - y) == INF


def test_double_with_vertical_tangent_is_infinity():
    # 6^3 + 7 = 223 = 0 mod 223, so (6, 0) is on the curve with y = 0
    p = pt(6, 0)
    assert p + p == INF


def test_double_matches_rmul():
    p = pt(47, 71)
    assert p + p == 2 * p


def test_add_different_curves_raises():
    other = Point(FieldElement(1, PRIME), FieldElement(0, PRIME), A, FieldElement(222, PRIME))
    with pytest.raises(ValueError):
        pt(47, 71) + other


# --- scalar multiplication ---------------------------------------------------


@pytest.mark.parametrize(
    "s, x1, y1, x2, y2",
    [
        (2, 192, 105, 49, 71),
        (2, 143, 98, 64, 168),
        (2, 47, 71, 36, 111),
        (4, 47, 71, 194, 51),
        (8, 47, 71, 116, 55),
        (21, 47, 71, None, None),
    ],
)
def test_rmul(s, x1, y1, x2, y2):
    assert s * pt(x1, y1) == pt(x2, y2)


def test_rmul_zero_and_one():
    p = pt(47, 71)
    assert 0 * p == INF
    assert 1 * p == p


@pytest.mark.parametrize("s", range(1, 25))
def test_rmul_matches_repeated_addition(s):
    p = pt(47, 71)
    expected = INF
    for _ in range(s):
        expected = expected + p
    assert s * p == expected


def test_order_of_47_71_is_21():
    p = pt(47, 71)
    for k in range(1, 21):
        assert k * p != INF
    assert 21 * p == INF
    assert 22 * p == p


# --- secp256k1 ---------------------------------------------------------------

SECP_P = 2**256 - 2**32 - 977
SECP_N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
SECP_GX = 0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798
SECP_GY = 0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8


def secp_point(x: int | None, y: int | None) -> Point:
    a = FieldElement(0, SECP_P)
    b = FieldElement(7, SECP_P)
    if x is None or y is None:
        return Point(None, None, a, b)
    return Point(FieldElement(x, SECP_P), FieldElement(y, SECP_P), a, b)


def test_secp256k1_generator_on_curve():
    secp_point(SECP_GX, SECP_GY)


def test_secp256k1_generator_order():
    g = secp_point(SECP_GX, SECP_GY)
    assert SECP_N * g == secp_point(None, None)
    assert (SECP_N - 1) * g == secp_point(SECP_GX, SECP_P - SECP_GY)
