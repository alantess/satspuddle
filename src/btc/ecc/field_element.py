"""Elements of a prime finite field F_p, the arithmetic under elliptic-curve points.

Typical usage example:

    a, b = FieldElement(7, 13), FieldElement(12, 13)
    a + b    # FieldElement(6, 13)
    a**-1    # the inverse of a
"""

from typing import Self

__all__ = ["FieldElement"]


class FieldElement:
    """An element of the finite field F_prime.

    Attributes:
        num: The value, in [0, prime).
        prime: The field's order.
    """

    __slots__ = ("num", "prime")

    def __init__(self, num: int, prime: int) -> None:
        if not 0 <= num < prime:
            raise ValueError(f"{num} is not in the field F_{prime}.")
        self.num = num
        self.prime = prime

    def __repr__(self) -> str:
        return f"FieldElement({self.num}, {self.prime})"

    def _new(self, num: int) -> Self:
        return type(self)(num, self.prime)

    def _check_same_field(self, other: FieldElement) -> None:
        if self.prime != other.prime:
            raise ValueError(f"{self} and {other} are not in the same field.")

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, FieldElement):
            return NotImplemented
        return self.num == other.num and self.prime == other.prime

    def __hash__(self) -> int:
        return hash((self.num, self.prime))

    def __neg__(self) -> Self:
        return self._new(-self.num % self.prime)

    def __add__(self, other: FieldElement) -> Self:
        self._check_same_field(other)
        return self._new((self.num + other.num) % self.prime)

    def __sub__(self, other: FieldElement) -> Self:
        self._check_same_field(other)
        return self._new((self.num - other.num) % self.prime)

    def __mul__(self, other: FieldElement) -> Self:
        self._check_same_field(other)
        return self._new(self.num * other.num % self.prime)

    def __rmul__(self, coefficient: int) -> Self:
        if not isinstance(coefficient, int):
            return NotImplemented
        return self._new(self.num * coefficient % self.prime)

    def __pow__(self, exponent: int) -> Self:
        if self.num == 0:
            if exponent < 0:
                raise ZeroDivisionError(f"0 has no inverse in F_{self.prime}.")
            return self._new(1 if exponent == 0 else 0)
        # Fermat: a**(p-1) == 1 for a != 0, so the exponent can be reduced mod p-1.
        return self._new(pow(self.num, exponent % (self.prime - 1), self.prime))

    def __truediv__(self, other: FieldElement) -> Self:
        self._check_same_field(other)
        if other.num == 0:
            raise ZeroDivisionError(f"division by zero in F_{self.prime}.")
        return self._new(self.num * pow(other.num, -1, self.prime) % self.prime)
