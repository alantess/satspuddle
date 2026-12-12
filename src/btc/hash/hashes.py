"""Hash functions used throughout Bitcoin."""

import hashlib

__all__ = ["double_sha256", "hash160", "sha256"]


def sha256(data: bytes) -> bytes:
    """Single SHA-256 digest (32 bytes)."""
    return hashlib.sha256(data).digest()


def double_sha256(data: bytes) -> bytes:
    """SHA-256 applied twice, aka hash256 (32 bytes). Used for txids and checksums."""
    return hashlib.sha256(hashlib.sha256(data).digest()).digest()


def hash160(data: bytes) -> bytes:
    """RIPEMD-160 of SHA-256 (20 bytes). Used for P2PKH/P2SH address payloads."""
    return hashlib.new("ripemd160", hashlib.sha256(data).digest()).digest()
