"""Base58 and Base58Check encoding, as used for legacy Bitcoin addresses and WIF keys."""

from typing import Final

from btc.hash.hashes import double_sha256

__all__ = ["BASE58_ALPHABET", "encode", "decode", "encode_checksum", "decode_checksum"]

BASE58_ALPHABET: Final[str] = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
"""Bitcoin's alphabet: alphanumerics without 0, O, I and l, which are easy to confuse."""

_BASE: Final[int] = 58
_CHECKSUM_LEN: Final[int] = 4
_ZERO_CHAR: Final[str] = BASE58_ALPHABET[0]
_INDEX: Final[dict[str, int]] = {c: i for i, c in enumerate(BASE58_ALPHABET)}


def encode(data: bytes) -> str:
    """Encode bytes as Base58. Each leading zero byte becomes a leading '1'."""
    stripped = data.lstrip(b"\x00")
    n_zeros = len(data) - len(stripped)

    num = int.from_bytes(stripped, "big")
    digits: list[str] = []
    while num:
        num, rem = divmod(num, _BASE)
        digits.append(BASE58_ALPHABET[rem])
    digits.reverse()

    return _ZERO_CHAR * n_zeros + "".join(digits)


def decode(s: str) -> bytes:
    """Decode a Base58 string to bytes. Each leading '1' becomes a leading zero byte."""
    stripped = s.lstrip(_ZERO_CHAR)
    n_zeros = len(s) - len(stripped)

    num = 0
    try:
        for c in stripped:
            num = num * _BASE + _INDEX[c]
    except KeyError as e:
        raise ValueError(f"invalid base58 character: {e.args[0]!r}") from None

    body = num.to_bytes((num.bit_length() + 7) // 8, "big")
    return b"\x00" * n_zeros + body


def encode_checksum(payload: bytes) -> str:
    """Base58Check: append the first 4 bytes of double_sha256(payload), then encode."""
    return encode(payload + double_sha256(payload)[:_CHECKSUM_LEN])


def decode_checksum(s: str) -> bytes:
    """Decode Base58Check and verify its checksum. Returns the payload (version byte included)."""
    raw = decode(s)
    if len(raw) < _CHECKSUM_LEN:
        raise ValueError(f"base58check string too short: {s!r}")
    payload, checksum = raw[:-_CHECKSUM_LEN], raw[-_CHECKSUM_LEN:]
    expected = double_sha256(payload)[:_CHECKSUM_LEN]
    if checksum != expected:
        raise ValueError(f"bad checksum: got {checksum.hex()}, expected {expected.hex()}")
    return payload
