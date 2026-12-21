"""Merkle trees: how a block header commits to its transactions.

Hashes are paired and double-SHA256'd level by level until one is left; a level with an
odd count pairs its last hash with itself. Everything is in internal byte order.

Typical usage example:

    root, mutated = compute_merkle_root([tx.hash()[::-1] for tx in block.transactions])
    root == block.header.hash_merkle_root and not mutated
"""

from collections.abc import Sequence
from itertools import zip_longest

from satspuddle.hash.hashes import double_sha256
from satspuddle.utils.constants import HASH_SIZE

__all__ = ["compute_merkle_root"]


def compute_merkle_root(hashes: Sequence[bytes]) -> tuple[bytes, bool]:
    """Compute the Merkle root and whether the tree is mutated, as Core's ComputeMerkleRoot.

    Mutated means some level has an equal pair (CVE-2012-2459): duplicating a list's last
    hashes gives the same root, so the root alone can't tell the two lists apart.

    Args:
        hashes: Txids in internal byte order, in block order.
    """
    if not hashes:
        return bytes(HASH_SIZE), False
    level = hashes
    mutated = False
    while len(level) > 1:
        mutated = mutated or _has_equal_pair(level)
        level = _next_level(level)
    return level[0], mutated


def _next_level(level: Sequence[bytes]) -> list[bytes]:
    pairs = zip_longest(level[::2], level[1::2], fillvalue=level[-1])  # odd: last pairs itself
    return [double_sha256(left + right) for left, right in pairs]


def _has_equal_pair(level: Sequence[bytes]) -> bool:
    return any(left == right for left, right in zip(level[::2], level[1::2], strict=False))
