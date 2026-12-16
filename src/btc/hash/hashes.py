"""Hash functions used throughout Bitcoin.

``double_sha256`` (hash256) hashes txids, block headers and checksums; ``hash160``
(RIPEMD-160 of SHA-256) makes the 20-byte payloads of P2PKH and P2SH scripts.

Typical usage example:

    txid = double_sha256(tx.serialized_legacy())[::-1].hex()
    pubkey_hash = hash160(pubkey.sec())
"""

import hashlib

__all__ = ["double_sha256", "hash160", "ripemd160", "sha1", "sha256"]


def sha1(data: bytes) -> bytes:  # only OP_SHA1 uses it
    return hashlib.sha1(data).digest()


def ripemd160(data: bytes) -> bytes:
    return hashlib.new("ripemd160", data).digest()


def sha256(data: bytes) -> bytes:
    return hashlib.sha256(data).digest()


def double_sha256(data: bytes) -> bytes:
    return hashlib.sha256(hashlib.sha256(data).digest()).digest()


def hash160(data: bytes) -> bytes:
    return hashlib.new("ripemd160", hashlib.sha256(data).digest()).digest()
