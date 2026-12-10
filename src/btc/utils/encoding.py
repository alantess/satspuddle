"""Integer <-> bytes conversions used by Bitcoin's wire formats."""

__all__ = ["little_endian_to_int", "int_to_little_endian"]


def little_endian_to_int(b: bytes) -> int:
    return int.from_bytes(b, "little")


def int_to_little_endian(n: int, length: int) -> bytes:
    return n.to_bytes(length, "little")
