from typing import Final, Self

from btc.ecc.constants import GX, GY, A, B, N
from btc.ecc.field_element import FieldElement, S256Field
from btc.ecc.signature import Signature
from btc.utils.log import get_logger

log = get_logger("point")


def _plain(value: float | FieldElement) -> str:
    """A coordinate without its field, which the Point repr shows once."""
    return str(value.num) if isinstance(value, FieldElement) else str(value)


class Point[T: (float, FieldElement)]:
    """A point on y**2 = x**3 + a*x + b.

    Coordinates are either real numbers (float; ints are accepted) or field
    elements. x = y = None is the point at infinity, the group identity.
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
        """Build a point on the same curve as self."""
        return type(self)(x, y, self.a, self.b)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Point):
            return NotImplemented
        return (
            self.x == other.x
            and self.y == other.y
            and self.a == other.a
            and self.b == other.b
        )

    __hash__ = None  # type: ignore[assignment]  # mutable and compared by value

    def __add__(self, other: Self) -> Self:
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
        if self.y != other.y or self.y == 0 * self.x:
            log.debug("%s + %s is the point at infinity", self, other)
            return self._new(None, None)

        # P == Q: tangent line
        s = (3 * self.x**2 + self.a) / (2 * self.y)
        x = s**2 - 2 * self.x
        y = s * (self.x - x) - self.y
        return self._new(x, y)

    def __rmul__(self, coefficient: int) -> Self:
        """Scalar multiplication by double-and-add."""
        coef = coefficient
        current = self
        result = self._new(None, None)
        while coef:
            if coef & 1:
                result += current
            current += current
            coef >>= 1
        return result


class S256Point(Point[FieldElement]):
    """A point on secp256k1."""

    def __init__(
        self,
        x: int | FieldElement,
        y: int | FieldElement,
    ) -> None:
        if isinstance(x, int):
            x = S256Field(x)
        if isinstance(y, int):
            y = S256Field(y)
        super().__init__(x, y, S256Field(A), S256Field(B))

    def __repr__(self) -> str:
        if self.x is None or self.y is None:
            return "S256Point(infinity)"
        return f"S256Point(0x{self.x.num:064x}, 0x{self.y.num:064x})"

    def _new(self, x: FieldElement | None, y: FieldElement | None) -> Self:
        return type(self)(x, y)

    def __rmul__(self, coefficient: int) -> Self:
        # nG = O, so the scalar can be reduced mod N first.
        return super().__rmul__(coefficient % N)

    def verify(self, z: int, sig: Signature) -> bool:
        """Check that sig signs the message hash z for this public key."""
        # Fermat's little theorem: 1/s = s**(N-2) mod N
        s_inv = pow(sig.s, N - 2, N)
        u = z * s_inv % N
        v = sig.r * s_inv % N
        total = u * G + v * self
        if total.x is None:
            log.debug("verify: u*G + v*P is the point at infinity")
            return False
        return total.x.num == sig.r

    def sec(self, compressed: bool = True):
        if compressed:
            prefix = b"\x02" if self.y.num % 2 == 0 else b"\x03"
            return prefix + self.x.num.to_bytes(32, "big")
        else:
            return (
                b"\x04"
                + self.x.num.to_bytes(32, "big")
                + self.y.num.to_bytes(32, "big")
            )


G: Final[S256Point] = S256Point(GX, GY)
"""The secp256k1 base point."""
