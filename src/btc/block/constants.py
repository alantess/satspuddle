"""Block and proof-of-work constants."""

from typing import Final

__all__ = ["BITS_MASK", "BITS_SIGN", "HEADER_SIZE", "MAX_BLOCK_WEIGHT", "MAX_TARGET", "TWO_WEEKS"]

HEADER_SIZE: Final[int] = 80
"""A serialized block header: version, two hashes, time, bits, nonce."""

TWO_WEEKS: Final[int] = 60 * 60 * 24 * 14
"""Target duration of a 2016-block difficulty period, in seconds."""

MAX_TARGET: Final[int] = 0xFFFF * 256 ** (0x1D - 3)
"""The easiest allowed target (difficulty 1), i.e. bits = 0x1d00ffff."""

BITS_MASK: Final[int] = 0x007FFFFF
"""The mantissa of compact bits: the low 3 bytes without the sign bit."""

BITS_SIGN: Final[int] = 0x00800000
"""The mantissa's sign bit; a negative target is invalid."""

MAX_BLOCK_WEIGHT: Final[int] = 4_000_000
"""BIP 141 block weight limit; the old 1 MB size cap times 4 (Core's MAX_BLOCK_WEIGHT)."""
