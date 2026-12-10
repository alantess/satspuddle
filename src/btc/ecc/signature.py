from typing import Self


class Signature:
    """An ECDSA signature (r, s) over secp256k1."""

    __slots__ = ("r", "s")

    def __init__(self, r: int, s: int) -> None:
        self.r = r
        self.s = s

    def __repr__(self) -> str:
        return f"Signature(r=0x{self.r:064x}, s=0x{self.s:064x})"

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Signature):
            return NotImplemented
        return self.r == other.r and self.s == other.s

    def __hash__(self) -> int:
        return hash((self.r, self.s))

    def der(self) -> bytes:
        raise NotImplementedError

    @classmethod
    def parse(cls, signature_bin: bytes) -> Self:
        raise NotImplementedError
