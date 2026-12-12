"""Elliptic curve point tests over the integers.

All tests use the curve y^2 = x^3 + 5x + 7 with plain int coordinates.
Finite field curves are covered in test_ecc.py.
"""

import pytest

from btc.ecc.point import Point

A = 5
B = 7
INF = Point(None, None, A, B)


def pt(x: int | None, y: int | None) -> Point:
    """Build a point on y^2 = x^3 + 5x + 7 (None, None -> infinity)."""
    return Point(x, y, A, B)


# --- on curve ----------------------------------------------------------------


@pytest.mark.parametrize("x, y", [(3, -7), (3, 7), (18, 77), (-1, -1), (2, 5)])
def test_on_curve_valid(x, y):
    pt(x, y)


@pytest.mark.parametrize("x, y", [(-2, 4), (5, 7)])
def test_on_curve_invalid(x, y):
    with pytest.raises(ValueError):
        pt(x, y)


# --- equality ----------------------------------------------------------------


def test_eq_and_ne():
    a, b = pt(3, 7), pt(18, 77)
    assert a != b
    assert a == pt(3, 7)
    assert not a != a  # noqa: SIM202, PLR0124 -- exercises __ne__


# --- addition ----------------------------------------------------------------


@pytest.mark.parametrize("x, y", [(2, 5), (3, 7), (-1, -1)])
def test_add_identity(x, y):
    p = pt(x, y)
    assert INF + p == p
    assert p + INF == p


@pytest.mark.parametrize("x, y", [(2, 5), (3, 7), (-1, -1)])
def test_add_inverse_is_infinity(x, y):
    assert pt(x, y) + pt(x, -y) == INF


@pytest.mark.parametrize("x1, y1, x2, y2, x3, y3", [(3, 7, -1, -1, 2, -5)])
def test_add(x1, y1, x2, y2, x3, y3):
    assert pt(x1, y1) + pt(x2, y2) == pt(x3, y3)


@pytest.mark.parametrize("x1, y1, x3, y3", [(-1, 1, 18, -77)])
def test_double(x1, y1, x3, y3):
    p = pt(x1, y1)
    assert p + p == pt(x3, y3)


# --- negation / scalar multiplication ----------------------------------------


def test_neg():
    assert -pt(3, 7) == pt(3, -7)
    assert -INF == INF


def test_negative_scalar():
    # 2 * (-1, 1) == (18, -77), so -2 * (-1, 1) == (18, 77)
    assert -2 * pt(-1, 1) == pt(18, 77)


def test_rmul_matches_addition():
    # Over the reals the unused doubling past the top bit used to leave the
    # integers (4 * (-1, 1)) and fail the float on-curve check.
    p = pt(-1, 1)
    assert 2 * p == p + p
