"""Integer <-> bytes conversions used by Bitcoin's wire formats."""

from typing import BinaryIO, Final

__all__ = ["little_endian_to_int", "int_to_little_endian", "read_varint", "encode_varint"]

_VARINT_FORMS: Final[dict[int, tuple[int, int]]] = {
    0xFD: (2, 0xFD),
    0xFE: (4, 0x1_0000),
    0xFF: (8, 0x1_0000_0000),
}


def little_endian_to_int(b: bytes) -> int:
    return int.from_bytes(b, "little")


def int_to_little_endian(n: int, length: int) -> bytes:
    return n.to_bytes(length, "little")


def _read_exact(stream: BinaryIO, n: int) -> bytes:
    """Read exactly n bytes, raising instead of silently returning fewer."""
    data = stream.read(n)
    if len(data) != n:
        raise ValueError(f"unexpected end of stream: wanted {n} bytes, got {len(data)}.")
    return data


def read_varint(stream: BinaryIO) -> int:
    """Read a variable-length integer (Bitcoin's CompactSize) from stream."""
    prefix = _read_exact(stream, 1)[0]
    form = _VARINT_FORMS.get(prefix)
    if form is None:
        return prefix

    width, minimum = form
    n = little_endian_to_int(_read_exact(stream, width))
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
