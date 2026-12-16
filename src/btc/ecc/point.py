"""Points on a short Weierstrass curve y**2 = x**3 + a*x + b.

Coordinates are real numbers, to experiment with, or field elements for real curves;
secp256k1 builds on this.

Typical usage example:

    a, b = FieldElement(0, 223), FieldElement(7, 223)
    p = Point(FieldElement(192, 223), FieldElement(105, 223), a, b)
    p + p
    5 * p
"""

from typing import Self

from btc.ecc.field_element import FieldElement
from btc.utils.log import get_logger

__all__ = ["Point"]

log = get_logger("point")


def _plain(value: float | FieldElement) -> str:
    return str(value.num) if isinstance(value, FieldElement) else str(value)


class Point[T: (float, FieldElement)]:
    """A point on y**2 = x**3 + a*x + b; x = y = None is the point at infinity.

    Attributes:
        x: The x coordinate (float, int or FieldElement), or None at infinity.
        y: The y coordinate, or None at infinity.
        a: The curve's a coefficient.
        b: The curve's b coefficient.
    """

    def __init__(self, x: T | None, y: T | None, a: T, b: T) -> None:
        self.x = x
        self.y = y
        self.a = a
        self.b = b

        if x is None or y is None:
            if x is not None or y is not None:
                raise ValueError(f"({x}, {y}): x and y must both be None or both set.")
            return

        if y**2 != x**3 + a * x + b:
            raise ValueError(f"({x}, {y}) is not on the curve y^2 = x^3 + {a}x + {b}.")

    def __repr__(self) -> str:
        if self.x is None or self.y is None:
            coords = "infinity"
        else:
            coords = f"{_plain(self.x)}, {_plain(self.y)}"
        curve = f"a={_plain(self.a)}, b={_plain(self.b)}"
        if isinstance(self.a, FieldElement):
            curve += f", p={self.a.prime}"
        return f"{type(self).__name__}({coords}, {curve})"

    def _new(self, x: T | None, y: T | None) -> Self:
        return type(self)(x, y, self.a, self.b)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Point):
            return NotImplemented
        return self.x == other.x and self.y == other.y and self.a == other.a and self.b == other.b

    __hash__ = None  # type: ignore[assignment]  # mutable and compared by value

    def __neg__(self) -> Self:
        if self.x is None or self.y is None:
            return self
        return self._new(self.x, -self.y)

    def __add__(self, other: Self) -> Self:
        if not isinstance(other, Point):
            return NotImplemented
        if self.a != other.a or self.b != other.b:
            raise ValueError(f"{self} and {other} are not on the same curve.")

        # Identity: P + O = O + P = P
        if self.x is None or self.y is None:
            return other
        if other.x is None or other.y is None:
            return self

        # Distinct x: line through both points
        if self.x != other.x:
            s = (other.y - self.y) / (other.x - self.x)
            x = s**2 - self.x - other.x
            y = s * (self.x - x) - self.y
            return self._new(x, y)

        # Same x, so P == -Q (vertical line), or a vertical tangent (y == 0)
        if self.y != other.y or self.y == 0 * self.y:
            log.debug("%s + %s is the point at infinity", self, other)
            return self._new(None, None)

        # P == Q: tangent line
        s = (3 * self.x**2 + self.a) / (2 * self.y)
        x = s**2 - 2 * self.x
        y = s * (self.x - x) - self.y
        return self._new(x, y)

    def __rmul__(self, coefficient: int) -> Self:
        """Scalar multiplication by double-and-add."""
        if not isinstance(coefficient, int):
            return NotImplemented
        if coefficient < 0:
            return -((-coefficient) * self)

        current = self
        result = self._new(None, None)
        while coefficient:
            if coefficient & 1:
                result += current
            coefficient >>= 1
            if coefficient:  # skip the doubling after the top bit; it's never used
                current += current
        return result
