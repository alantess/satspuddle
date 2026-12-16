"""The secp256k1 curve: its base field, points, the generator G and SEC/address encoding.

Typical usage example:

    pubkey = secret * G
    pubkey.sec()       # 33-byte compressed SEC
    pubkey.address()   # legacy P2PKH address
    S256Point.parse(sec).verify(z, signature)
"""

from typing import Final, Self

from btc.ecc.constants import GX, GY, A, B, N, P
from btc.ecc.field_element import FieldElement
from btc.ecc.point import Point
from btc.ecc.signature import Signature
from btc.hash import base58, hashes
from btc.utils.log import get_logger

__all__ = ["G", "S256Field", "S256Point"]

log = get_logger("secp256k1")

_SEC_UNCOMPRESSED: Final = b"\x04"
_SEC_EVEN: Final = b"\x02"
_SEC_ODD: Final = b"\x03"

_P2PKH_MAINNET: Final = b"\x00"
_P2PKH_TESTNET: Final = b"\x6f"


class S256Field(FieldElement):
    """An element of the secp256k1 base field F_P.

    Attributes:
        num: The value, in [0, P).
    """

    __slots__ = ()

    def __init__(self, num: int) -> None:
        super().__init__(num, P)

    def __repr__(self) -> str:
        return f"S256Field(0x{self.num:064x})"

    def _new(self, num: int) -> Self:
        return type(self)(num)

    def sqrt(self) -> Self:
        """Return a square root of self; the other root is its negation."""
        # P % 4 == 3, so if a root exists it is self**((P + 1) / 4).
        root = self ** ((P + 1) // 4)
        if root * root != self:
            raise ValueError(f"{self} is not a square in F_P.")
        return root


_A: Final = S256Field(A)
_B: Final = S256Field(B)


class S256Point(Point[FieldElement]):
    """A point on secp256k1; S256Point(None, None) is the point at infinity.

    Attributes:
        x: The x coordinate as an S256Field, or None at infinity.
        y: The y coordinate as an S256Field, or None at infinity.
    """

    def __init__(self, x: int | FieldElement | None, y: int | FieldElement | None) -> None:
        if isinstance(x, int):
            x = S256Field(x)
        if isinstance(y, int):
            y = S256Field(y)
        super().__init__(x, y, _A, _B)

    def __repr__(self) -> str:
        if self.x is None or self.y is None:
            return "S256Point(infinity)"
        return f"S256Point(0x{self.x.num:064x}, 0x{self.y.num:064x})"

    def _new(self, x: FieldElement | None, y: FieldElement | None) -> Self:
        return type(self)(x, y)

    def __rmul__(self, coefficient: int) -> Self:
        if not isinstance(coefficient, int):
            return NotImplemented
        # N*G = O, so the scalar can be reduced mod N first (this also makes it non-negative).
        return super().__rmul__(coefficient % N)

    def verify(self, z: int, sig: Signature) -> bool:
        """Check that sig is this public key's ECDSA signature of z.

        Args:
            z: The signed message hash (the sighash), as an int.
            sig: The signature to check.
        """
        if not (1 <= sig.r < N and 1 <= sig.s < N):
            log.debug("verify: r or s is out of range [1, N)")
            return False
        s_inv = pow(sig.s, -1, N)
        u = z * s_inv % N
        v = sig.r * s_inv % N
        total = u * G + v * self
        if total.x is None:
            log.debug("verify: u*G + v*P is the point at infinity")
            return False
        return total.x.num == sig.r

    # --- serialization ------------------------------------------------------

    def sec(self, compressed: bool = True) -> bytes:
        """Encode as SEC1: 33 bytes compressed, 65 bytes uncompressed."""
        if self.x is None or self.y is None:
            raise ValueError("the point at infinity has no SEC encoding.")
        x = self.x.num.to_bytes(32, "big")
        if compressed:
            return (_SEC_ODD if self.y.num & 1 else _SEC_EVEN) + x
        return _SEC_UNCOMPRESSED + x + self.y.num.to_bytes(32, "big")

    @classmethod
    def parse(cls, sec: bytes) -> Self:
        """Parse a SEC1 public key, compressed or uncompressed."""
        prefix = sec[:1]
        if prefix == _SEC_UNCOMPRESSED:
            if len(sec) != 65:
                raise ValueError(f"uncompressed SEC must be 65 bytes, got {len(sec)}.")
            return cls(int.from_bytes(sec[1:33], "big"), int.from_bytes(sec[33:], "big"))

        if prefix in (_SEC_EVEN, _SEC_ODD):
            if len(sec) != 33:
                raise ValueError(f"compressed SEC must be 33 bytes, got {len(sec)}.")
            x = S256Field(int.from_bytes(sec[1:], "big"))
            y = (x**3 + _B).sqrt()
            if (y.num & 1) != (prefix == _SEC_ODD):
                y = -y
            return cls(x, y)

        raise ValueError(f"unknown SEC prefix: {prefix.hex() or '<empty>'}.")

    def hash160(self, compressed: bool = True) -> bytes:
        return hashes.hash160(self.sec(compressed))

    def address(self, compressed: bool = True, testnet: bool = False) -> str:
        """Return the legacy P2PKH address (Base58Check) for this key."""
        version = _P2PKH_TESTNET if testnet else _P2PKH_MAINNET
        return base58.encode_checksum(version + self.hash160(compressed))


G: Final = S256Point(GX, GY)
"""The secp256k1 base point."""
