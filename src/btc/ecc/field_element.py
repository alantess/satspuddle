from typing import Self

from btc.ecc.constants import P


class FieldElement:
    """An element of the finite field F_prime."""

    __slots__ = ("num", "prime")

    def __init__(self, num: int, prime: int) -> None:
        if not 0 <= num < prime:
            raise ValueError(f"{num} is not in the field F_{prime}.")
        self.num = num
        self.prime = prime

    def __repr__(self) -> str:
        return f"FieldElement({self.num}, {self.prime})"

    def _check_primes(self, other: FieldElement) -> None:
        if self.prime != other.prime:
            raise ValueError(f"{self} and {other} are not in the same field.")

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, FieldElement):
            return NotImplemented
        return self.num == other.num and self.prime == other.prime

    def __hash__(self) -> int:
        return hash((self.num, self.prime))

    def __add__(self, other: FieldElement) -> Self:
        self._check_primes(other)
        return self._new((self.num + other.num) % self.prime)

    def __sub__(self, other: FieldElement) -> Self:
        self._check_primes(other)
        return self._new((self.num - other.num) % self.prime)

    def __mul__(self, other: FieldElement) -> Self:
        self._check_primes(other)
        return self._new((self.num * other.num) % self.prime)

    def __rmul__(self, coefficient: int) -> Self:
        return self._new((self.num * coefficient) % self.prime)

    def __pow__(self, exponent: int) -> Self:
        n = exponent % (self.prime - 1)
        return self._new(pow(self.num, n, self.prime))

    def __truediv__(self, other: FieldElement) -> Self:
        self._check_primes(other)
        # Fermat's little theorem: 1/b = b**(p-2) mod p
        inv = pow(other.num, self.prime - 2, self.prime)
        return self._new((self.num * inv) % self.prime)

    def _new(self, num: int) -> Self:
        """Build an element of the same field (and subclass) as self."""
        return type(self)(num, self.prime)


class S256Field(FieldElement):
    """An element of the secp256k1 base field F_P."""

    __slots__ = ()

    def __init__(self, num: int, prime: int = P) -> None:
        super().__init__(num, prime)

    def __repr__(self) -> str:
        return f"S256Field(0x{self.num:064x})"

    def sqrt(self) -> Self:
        # P % 4 == 3, so a square root is a**((P + 1) / 4)
        return self ** ((P + 1) // 4)
