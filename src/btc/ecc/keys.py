"""Private keys: ECDSA signing with deterministic nonces (RFC 6979) and WIF export.

Typical usage example:

    key = PrivateKey(secret)
    sig = key.sign(z)
    key.point.verify(z, sig)  # True
    key.wif()
"""

import hmac
from hashlib import sha256
from typing import Final

from btc.ecc.constants import N
from btc.ecc.secp256k1 import G, S256Point
from btc.ecc.signature import Signature
from btc.hash.base58 import encode_checksum

__all__ = ["PrivateKey"]

_V_INIT: Final = b"\x01" * 32
_K_INIT: Final = b"\x00" * 32
_MAINNET_PREFIX: Final = b"\x80"
_TESTNET_PREFIX: Final = b"\xef"
_SUFFIX_COMPRESSED: Final = b"\x01"


def _hmac(key: bytes, data: bytes) -> bytes:
    return hmac.new(key, data, sha256).digest()


class PrivateKey:
    """A secp256k1 private key and its public key.

    Attributes:
        secret: The private key, an int in [1, N).
        point: The public key, secret * G.
    """

    def __init__(self, secret: int) -> None:
        self.secret = secret
        self.point: S256Point = secret * G

    def hex(self) -> str:
        return f"{self.secret:064x}"

    def sign(self, z: int) -> Signature:
        """Sign z with ECDSA, returning a low-S signature.

        Args:
            z: The message hash (the sighash) to sign, as an int.
        """
        k = self.deterministic_k(z)
        point = k * G
        assert point.x is not None
        r = point.x.num
        k_ = pow(k, N - 2, N)
        s = (z + r * self.secret) * k_ % N
        if s > N // 2:
            s = N - s
        return Signature(r, s)

    def wif(self, compressed: bool = True, testnet: bool = False) -> str:
        """Export the key in Wallet Import Format (Base58Check)."""
        secret_bytes = self.secret.to_bytes(32, "big")
        prefix = _TESTNET_PREFIX if testnet else _MAINNET_PREFIX
        suffix = _SUFFIX_COMPRESSED if compressed else b""
        return encode_checksum(prefix + secret_bytes + suffix)

    def deterministic_k(self, z: int) -> int:
        """Return the ECDSA nonce for signing z, per RFC 6979 with HMAC-SHA256."""
        z_bytes = (z % N).to_bytes(32, "big")
        secret_bytes = self.secret.to_bytes(32, "big")

        v, k = _V_INIT, _K_INIT
        k = _hmac(k, v + b"\x00" + secret_bytes + z_bytes)  # (d)
        v = _hmac(k, v)  # (e)
        k = _hmac(k, v + b"\x01" + secret_bytes + z_bytes)  # (f)
        v = _hmac(k, v)  # (g)

        while True:  # (h)
            v = _hmac(k, v)
            candidate = int.from_bytes(v, "big")
            if 1 <= candidate < N:
                return candidate
            # Out of range (probability ~2**-128): mix in 0x00 and try again.
            k = _hmac(k, v + b"\x00")
            v = _hmac(k, v)
