"""Constants shared across packages: fixed-width integer bounds, hash size, COIN."""

from typing import Final

__all__ = [
    "COIN",
    "HASH160_SIZE",
    "HASH_SIZE",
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

# A double SHA-256 or SHA-256 digest: txids, block hashes, merkle roots.
HASH_SIZE: Final[int] = 32

# A RIPEMD-160 of a SHA-256 (hash160): P2PKH and P2SH hashes, P2WPKH programs.
HASH160_SIZE: Final[int] = 20

# Satoshis per bitcoin (Core's COIN); the node's RPC reports amounts in BTC.
COIN: Final[int] = 100_000_000
