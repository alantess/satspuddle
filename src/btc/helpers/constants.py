"""secp256k1 curve parameters.

The curve is y**2 = x**3 + A*x + B over the finite field of order P.

This module must stay a leaf (no imports from btc.ecc): field_element and
point both import it, so importing either of them here creates a cycle.
The generator point itself, G, is built in btc.ecc.point from GX and GY.
"""

from typing import Final

__all__ = [
    "SIGHASH_ALL",
    "SIGHASH_NONE",
    "SIGHASH_SINGLE",
    "BASE58_ALPHABET",
    "TWO_WEEKS",
    "MAX_TARGET",
]

SIGHASH_ALL: Final[int] = 1
SIGHASH_NONE: Final[int] = 2
SIGHASH_SINGLE: Final[int] = 3
BASE58_ALPHABET: Final[str] = (
    "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
)
TWO_WEEKS: Final[int] = 60 * 60 * 24 * 14
MAX_TARGET: Final[int] = 0xFFFF * 256 ** (0x1D - 3)
