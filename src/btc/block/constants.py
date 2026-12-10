"""Block and proof-of-work constants."""

from typing import Final

__all__ = ["TWO_WEEKS", "MAX_TARGET"]

TWO_WEEKS: Final[int] = 60 * 60 * 24 * 14
"""Target duration of a 2016-block difficulty period, in seconds."""

MAX_TARGET: Final[int] = 0xFFFF * 256 ** (0x1D - 3)
"""The easiest allowed target (difficulty 1), i.e. bits = 0x1d00ffff."""
