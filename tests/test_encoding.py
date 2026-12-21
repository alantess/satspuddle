"""Tests for varints (Bitcoin's CompactSize).

Typical usage example:

    uv run pytest tests/test_encoding.py
"""

from io import BytesIO

import pytest

from satspuddle.utils.encoding import encode_varint, read_varint


@pytest.mark.parametrize(
    "n, hex_",
    [
        (0, "00"),
        (100, "64"),
        (0xFC, "fc"),  # largest single-byte value
        (0xFD, "fdfd00"),  # smallest 0xfd form
        (550, "fd2602"),
        (0xFFFF, "fdffff"),
        (0x1_0000, "fe00000100"),  # smallest 0xfe form
        (0xFFFF_FFFF, "feffffffff"),
        (0x1_0000_0000, "ff0000000001000000"),  # smallest 0xff form
        (2**64 - 1, "ffffffffffffffffff"),
    ],
)
def test_varint_round_trip(n, hex_):
    assert encode_varint(n).hex() == hex_
    assert read_varint(BytesIO(bytes.fromhex(hex_))) == n


@pytest.mark.parametrize("n", [-1, 2**64])
def test_encode_varint_out_of_range(n):
    with pytest.raises(ValueError):
        encode_varint(n)


@pytest.mark.parametrize(
    "hex_",
    ["", "fd", "fd01", "fe010000", "ff01000000000000"],
    ids=["empty", "fd-no-body", "fd-short", "fe-short", "ff-short"],
)
def test_read_varint_truncated(hex_):
    with pytest.raises(ValueError, match="varint truncated"):
        read_varint(BytesIO(bytes.fromhex(hex_)))


@pytest.mark.parametrize(
    "hex_",
    ["fd0100", "fdfc00", "feffff0000", "ffffffffff00000000"],
    ids=["1-as-fd", "0xfc-as-fd", "0xffff-as-fe", "0xffffffff-as-ff"],
)
def test_read_varint_rejects_non_canonical(hex_):
    with pytest.raises(ValueError, match="non-canonical"):
        read_varint(BytesIO(bytes.fromhex(hex_)))
