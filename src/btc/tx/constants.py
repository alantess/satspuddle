"""Transaction constants."""

from typing import Final

__all__ = ["SIGHASH_ALL", "SIGHASH_NONE", "SIGHASH_SINGLE"]

SIGHASH_ALL: Final[int] = 1
SIGHASH_NONE: Final[int] = 2
SIGHASH_SINGLE: Final[int] = 3
