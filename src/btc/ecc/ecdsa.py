"""ECDSA public keys and verification over secp256k1, backed by OpenSSL.

The curve math runs in OpenSSL (the ``cryptography`` package), about 0.2 ms per
verification. Keys parse the way Core's CPubKey does, hybrid keys included, and any S
verifies: Core normalizes S before checking, and the low-S rule is policy (LOW_S).

Typical usage example:

    key = parse_public_key(sec)
    ok = key is not None and verify(key, digest, Signature.parse_lax(der))
"""

from typing import Final

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, utils

from btc.ecc.constants import SEC_UNCOMPRESSED_SIZE
from btc.ecc.signature import Signature

__all__ = ["PublicKey", "parse_public_key", "verify"]

type PublicKey = ec.EllipticCurvePublicKey

_CURVE: Final = ec.SECP256K1()
# The message is already a 32-byte hash (the sighash): sign and verify it as is.
_PREHASHED: Final = ec.ECDSA(utils.Prehashed(hashes.SHA256()))
_HYBRID_PREFIXES: Final = (0x06, 0x07)


def parse_public_key(sec: bytes) -> PublicKey | None:
    """Parse a SEC1 public key, or a hybrid one; None if it isn't a point on the curve."""
    if len(sec) == SEC_UNCOMPRESSED_SIZE and sec[0] in _HYBRID_PREFIXES:
        # "Hybrid": uncompressed, with y's parity in the prefix too (06 even, 07 odd).
        if sec[0] & 1 != sec[-1] & 1:
            return None
        sec = b"\x04" + sec[1:]
    try:
        return ec.EllipticCurvePublicKey.from_encoded_point(_CURVE, sec)
    except ValueError:
        return None


def verify(key: PublicKey, digest: bytes, sig: Signature) -> bool:
    """True if sig signs the 32-byte digest under key."""
    if not sig.r or not sig.s:  # lax parsing turns an out-of-range r or s into 0
        return False
    try:
        key.verify(utils.encode_dss_signature(sig.r, sig.s), digest, _PREHASHED)
    except InvalidSignature:
        return False
    return True
