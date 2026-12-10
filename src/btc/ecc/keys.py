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
    def __init__(self, secret: int) -> None:
        self.secret = secret
        self.point: S256Point = secret * G

    def hex(self) -> str:
        return f"{self.secret:064x}"

    def sign(self, z: int) -> Signature:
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
        """Wallet Import Format"""
        secret_bytes = self.secret.to_bytes(32, "big")
        prefix = _TESTNET_PREFIX if testnet else _MAINNET_PREFIX
        suffix = _SUFFIX_COMPRESSED if compressed else b""
        return encode_checksum(prefix + secret_bytes + suffix)

    def deterministic_k(self, z: int) -> int:
        """The ECDSA nonce for signing hash z, per RFC 6979 with HMAC-SHA256."""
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
