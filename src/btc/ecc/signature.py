"""ECDSA signatures and their strict DER serialization (BIP 66).

In a script_sig, a signature is followed by a one-byte sighash type that is not part
of the DER encoding: strip it before parsing. ``parse`` is strict (BIP 66);
``parse_lax`` accepts the malformed DER that was valid before BIP 66, as Core does when
it verifies.

Typical usage example:

    sig = Signature.parse(der)
    sig.der() == der
"""

from typing import Final, Self

from btc.ecc.constants import N

__all__ = ["Signature"]

_SEQUENCE: Final = 0x30
_INTEGER: Final = 0x02

# r and s are < 2**256, so each INTEGER body is at most 33 bytes (a 0x00 pad
# plus 32) and the whole signature at most 2 + 2 * (2 + 33) = 72 bytes.
# Every length therefore fits DER's single-byte "short form" (< 0x80).
_MIN_DER_LEN: Final = 8
_MAX_DER_LEN: Final = 72


def _encode_int(n: int) -> bytes:
    """Encode n as a DER INTEGER: tag, length, minimal big-endian two's complement."""
    if not 0 <= n < 2**256:
        raise ValueError(f"signature value out of range [0, 2**256): {n}")
    body = n.to_bytes(32, "big").lstrip(b"\x00")
    # DER integers are signed: pad with 0x00 if the high bit is set so it isn't
    # read as negative. Zero strips to nothing and encodes as a single 0x00.
    if not body or body[0] & 0x80:
        body = b"\x00" + body
    return bytes((_INTEGER, len(body))) + body


def _lax_integer(der: bytes, pos: int) -> tuple[bytes, int]:
    """Read the INTEGER at pos without DER's rules: (its bytes, the position after it)."""
    if pos >= len(der) or der[pos] != _INTEGER:
        raise ValueError(f"expected an INTEGER tag (0x02) at byte {pos}.")
    pos += 1
    if pos == len(der):
        raise ValueError("truncated before an INTEGER length.")
    length = der[pos]
    pos += 1
    if length & 0x80:  # long form: the next (length & 0x7f) bytes hold the length
        count = length - 0x80
        if count > len(der) - pos:
            raise ValueError("INTEGER length bytes run past the end.")
        while count and der[pos] == 0:  # leading zeros in the length don't count
            pos += 1
            count -= 1
        if count >= 4:
            raise ValueError("INTEGER length too large.")
        length = int.from_bytes(der[pos : pos + count], "big")
        pos += count
    if length > len(der) - pos:
        raise ValueError(f"INTEGER of {length} bytes runs past the end.")
    return der[pos : pos + length], pos + length


def _decode_int(der: bytes, offset: int) -> tuple[int, int]:
    """Read the DER INTEGER at offset, returning (value, offset just past it)."""
    if offset + 2 > len(der) or der[offset] != _INTEGER:
        raise ValueError(f"expected an INTEGER tag (0x02) at byte {offset}.")
    length = der[offset + 1]
    start, end = offset + 2, offset + 2 + length
    if length == 0 or end > len(der):
        raise ValueError(f"bad INTEGER length {length} at byte {offset + 1}.")

    body = der[start:end]
    if body[0] & 0x80:
        raise ValueError("negative INTEGER in signature.")
    if length > 1 and body[0] == 0 and not body[1] & 0x80:
        raise ValueError("INTEGER has an unnecessary leading zero byte.")
    return int.from_bytes(body, "big"), end


class Signature:
    """An ECDSA signature over secp256k1.

    Attributes:
        r: The x coordinate of the nonce point, mod N.
        s: The signature proof, mod N.
    """

    __slots__ = ("r", "s")

    def __init__(self, r: int, s: int) -> None:
        self.r = r
        self.s = s

    def __repr__(self) -> str:
        return f"Signature(r=0x{self.r:064x}, s=0x{self.s:064x})"

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Signature):
            return NotImplemented
        return self.r == other.r and self.s == other.s

    def __hash__(self) -> int:
        return hash((self.r, self.s))

    def der(self) -> bytes:
        """Serialize as DER: 0x30 <len> 0x02 <len> <r> 0x02 <len> <s>."""
        body = _encode_int(self.r) + _encode_int(self.s)
        return bytes((_SEQUENCE, len(body))) + body

    @classmethod
    def parse(cls, der: bytes) -> Self:
        """Parse a strict DER signature (BIP 66).

        Args:
            der: The bare signature, without a script_sig's trailing sighash byte.
        """
        if not _MIN_DER_LEN <= len(der) <= _MAX_DER_LEN:
            raise ValueError(f"DER signature must be 8-72 bytes, got {len(der)}.")
        if der[0] != _SEQUENCE:
            raise ValueError(f"expected a SEQUENCE tag (0x30), got 0x{der[0]:02x}.")
        if der[1] != len(der) - 2:
            raise ValueError(f"SEQUENCE length {der[1]} != {len(der) - 2} remaining bytes.")

        r, offset = _decode_int(der, 2)
        s, offset = _decode_int(der, offset)
        if offset != len(der):
            raise ValueError(f"{len(der) - offset} trailing bytes after s.")
        return cls(r, s)

    @classmethod
    def parse_lax(cls, der: bytes) -> Self:
        """Parse DER leniently, like Core's ecdsa_signature_parse_der_lax, which verifies with it.

        Accepts what signatures before BIP 66 (block 363,725) could get away with: long-form
        lengths, padded or negative-looking integers, any sequence length, trailing bytes.
        An r or s too large for the curve gives Signature(0, 0), which never verifies.

        Args:
            der: The bare signature, without a script_sig's trailing sighash byte.
        """
        if not der or der[0] != _SEQUENCE:
            raise ValueError("expected a SEQUENCE tag (0x30).")
        if len(der) < 2:
            raise ValueError("truncated before the SEQUENCE length.")
        pos, length = 2, der[1]
        if length & 0x80:  # long form: skip the length bytes, the value is never used
            length -= 0x80
            if length > len(der) - pos:
                raise ValueError("SEQUENCE length runs past the end.")
            pos += length
        r_bytes, pos = _lax_integer(der, pos)
        s_bytes, _ = _lax_integer(der, pos)  # anything after s is ignored
        r, s = int.from_bytes(r_bytes, "big"), int.from_bytes(s_bytes, "big")
        if r >= N or s >= N:
            return cls(0, 0)  # Core's "correctly parsed but invalid" signature
        return cls(r, s)
