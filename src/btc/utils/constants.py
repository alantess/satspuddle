"""Fixed-width integer bounds shared across the wire formats and the script interpreter."""

from typing import Final

__all__ = [
    "INT32_MAX",
    "INT32_MIN",
    "INT32_RANGE",
    "INT64_MAX",
    "INT64_MIN",
    "INT64_RANGE",
    "UINT32_MAX",
    "UINT32_RANGE",
]

INT32_MIN: Final[int] = -(2**31)
INT32_MAX: Final[int] = 2**31 - 1
UINT32_MAX: Final[int] = 2**32 - 1
INT64_MIN: Final[int] = -(2**63)
INT64_MAX: Final[int] = 2**63 - 1

# Inclusive (min, max) bounds, for range checks.
INT32_RANGE: Final[tuple[int, int]] = (INT32_MIN, INT32_MAX)
UINT32_RANGE: Final[tuple[int, int]] = (0, UINT32_MAX)
INT64_RANGE: Final[tuple[int, int]] = (INT64_MIN, INT64_MAX)
