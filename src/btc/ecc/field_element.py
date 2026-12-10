import rich.repr

from btc.ecc.constants import P
from btc.utils.log import get_logger

log = get_logger("field_element")


@rich.repr.auto
class FieldElement[T: (int)]:
    def __init__(self, num: T, prime: T) -> None:
        if num >= prime or num < 0:
            err = f"Number: {num} - is not located on the prime field ({prime})"
            log.error(err)
            raise ValueError(err)

        self.num = num
        self.prime = prime

    def __repr__(self) -> str:
        return f"FieldElement[{self.num}][{self.prime}]"

    def _check_primes(self, value: "FieldElement") -> None:
        if self.prime != value.prime:
            err = f"{self} and {value} are not on the same prime fields."
            log.error(err)
            raise ValueError(err)

    def __eq__(self, value: "FieldElement", /) -> bool:
        if value is None:
            return False
        return self.num == value.num and self.prime == value.prime

    def __ne__(self, value: "FieldElement", /) -> bool:
        return not (self == value)

    def __add__(self, value: "FieldElement") -> "FieldElement":
        self._check_primes(value)
        num = (self.num + value.num) % self.prime
        return self.__class__(num, self.prime)

    def __sub__(self, value: "FieldElement") -> "FieldElement":
        self._check_primes(value)
        num = (self.num - value.num) % self.prime
        return self.__class__(num, self.prime)

    def __mul__(self, value: "FieldElement") -> "FieldElement":
        self._check_primes(value)
        num = (self.num * value.num) % self.prime
        return self.__class__(num, self.prime)

    def __rmul__(self, coefficient) -> "FieldElement":
        num = (self.num * coefficient) % self.prime
        return self.__class__(num, self.prime)

    def __pow__(self, exponent) -> "FieldElement":
        n = exponent % (self.prime - 1)
        num = pow(self.num, n, self.prime)
        return self.__class__(num, self.prime)

    def __truediv__(self, value: "FieldElement") -> "FieldElement":
        self._check_primes(value)
        num = (self.num * pow(value.num, self.prime - 2, self.prime)) % self.prime
        return self.__class__(num, self.prime)


@rich.repr.auto
class S256Field[T](FieldElement):
    def __init__(self, num: T, prime: T = P) -> None:
        super().__init__(num, prime)

    def sqrt(self):
        return self ** ((P + 1) // 4)
