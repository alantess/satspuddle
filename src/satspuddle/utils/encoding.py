"""Integer <-> bytes conversions for Bitcoin's wire formats.

Little-endian fixed-width ints, and CompactSize varints for counts and lengths.

Typical usage example:

    encode_varint(300).hex()          # "fd2c01"
    read_varint(BytesIO(data))
    int_to_little_endian(1, 4).hex()  # "01000000"
"""

from typing import BinaryIO, Final

from satspuddle.utils.helpers import read_exact

__all__ = [
    "encode_varint",
    "hash_to_hex",
    "hex_to_hash",
    "int_to_little_endian",
    "little_endian_to_int",
    "read_varint",
]

_VARINT_FORMS: Final[dict[int, tuple[int, int]]] = {
    0xFD: (2, 0xFD),
    0xFE: (4, 0x1_0000),
    0xFF: (8, 0x1_0000_0000),
}


def little_endian_to_int(b: bytes, signed: bool = False) -> int:
    return int.from_bytes(b, "little", signed=signed)


def int_to_little_endian(n: int, length: int, signed: bool = False) -> bytes:
    return n.to_bytes(length, "little", signed=signed)


def hash_to_hex(h: bytes) -> str:
    """A hash in internal byte order (as serialized) as the hex the node shows: reversed."""
    return h[::-1].hex()


def hex_to_hash(s: str) -> bytes:
    """A hash as the node shows it (txid, block hash) in internal byte order."""
    return bytes.fromhex(s)[::-1]


def read_varint(stream: BinaryIO) -> int:
    """Read a CompactSize varint, rejecting non-canonical encodings."""
    prefix = read_exact(stream, 1, "varint")[0]
    form = _VARINT_FORMS.get(prefix)
    if form is None:
        return prefix

    width, minimum = form
    n = little_endian_to_int(read_exact(stream, width, "varint"))
    if n < minimum:
        raise ValueError(f"non-canonical varint: {n} encoded with prefix 0x{prefix:02x}.")
    return n


def encode_varint(n: int) -> bytes:
    if n < 0:
        raise ValueError(f"varint cannot be negative: {n}")
    if n < 0xFD:
        return bytes((n,))
    for prefix, (width, _) in _VARINT_FORMS.items():
        if n < 1 << (8 * width):
            return bytes((prefix,)) + int_to_little_endian(n, width)
    raise ValueError(f"varint too large (max 2**64 - 1): {n}")
