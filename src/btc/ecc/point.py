import rich.repr

from btc.ecc.field_element import FieldElement
from btc.utils.log import get_logger

log = get_logger("point")


@rich.repr.auto
class Point[T: (int, FieldElement)]:
    def __init__(self, x: T, y: T, a: T, b: T) -> None:
        self.x = x
        self.y = y
        self.a = a
        self.b = b

        if self.x is None and self.y is None:
            return

        if self.y**2 != self.x**3 + a * x + b:
            err = f"[{x},{y}] is not on the ECC. Equation not satisfied."
            log.error(err)
            raise ValueError(err)

    def __eq__(self, value: "Point") -> bool:
        return (
            self.x == value.x
            and self.y == value.y
            and self.a == value.a
            and self.b == value.b
        )

    def __ne__(self, value: "Point") -> bool:
        return not (self == value)

    def __rmul__(self, coefficient) -> "Point":
        coef = coefficient
        cur = self
        res = self.__class__(None, None, self.a, self.b)
        while coef:
            if coef & 1:
                res += cur
            cur += cur
            coef >>= 1
        return res

    def __add__(self, value: "Point") -> "Point":
        if self.a != value.a or self.b != value.b:
            err = f"Points a({self}) and b({value}) are not on the same curve."
            log.error(err)
            raise ValueError(err)

        if self.x is None:
            return value

        if value.x is None:
            return self

        # case 1
        if self.x == value.x and self.y != value.y:
            log.debug(f"Infinity point addition: {self} + {value}")
            return self.__class__(None, None, self.a, self.b)

        # case 2

        if self.x != value.x:
            s = (value.y - self.y) / (value.x - self.x)
            x = s**2 - self.x - value.x
            y = s * (self.x - x) - self.y
            return self.__class__(x, y, self.a, self.b)

        # case 3
        if self == value and self.y == 0 * self.x:
            return self.__class__(None, None, self.a, self.b)

        # case 4
        if self == value:
            s = (3 * self.x**2 + self.a) / (2 * self.y)
            x = s**2 - 2 * self.x
            y = s * (self.x - x) - self.y
            return self.__class__(x, y, self.a, self.b)
