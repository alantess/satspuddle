"""Tests for DER serialization of ECDSA signatures and their verification.

Typical usage example:

    uv run pytest tests/test_signature.py
"""

import random

import pytest

from btc.ecc.constants import N
from btc.ecc.ecdsa import parse_public_key, verify
from btc.ecc.signature import Signature

BOOK_SIG = Signature(
    0x37206A0610995C58074999CB9767B87AF4C4978DB68C06E8E6E81D282047A7C6,
    0x8CA63759C1157EBEAEC0D03CECCA119FC9A75BF8E6D0FA65C841C8E2738CDAEC,
)
BOOK_DER = bytes.fromhex(
    "3045022037206a0610995c58074999cb9767b87af4c4978db68c06e8e6e81d282047a7c6"
    "0221008ca63759c1157ebeaec0d03cecca119fc9a75bf8e6d0fa65c841c8e2738cdaec"
)


def test_der_known_vector():
    # r's top bit is clear (no pad, 32 bytes); s's is set (0x00 pad, 33 bytes)
    assert BOOK_SIG.der() == BOOK_DER
    assert Signature.parse(BOOK_DER) == BOOK_SIG


@pytest.mark.parametrize(
    "r, s, der_hex",
    [
        (1, 1, "3006020101020101"),
        (0x7F, 0x80, "300702017f02020080"),
        (0, 0x100, "300702010002020100"),
    ],
)
def test_der_small_values(r, s, der_hex):
    assert Signature(r, s).der().hex() == der_hex
    assert Signature.parse(bytes.fromhex(der_hex)) == Signature(r, s)


def test_der_round_trip_random():
    rng = random.Random(1234)
    for _ in range(500):
        # Mix full-size values with short ones to hit every padding case
        r = rng.randrange(1, N) >> rng.choice((0, 0, 8, 100, 250))
        s = rng.randrange(1, N) >> rng.choice((0, 0, 8, 100, 250))
        der = Signature(r, s).der()
        assert len(der) <= 72
        assert Signature.parse(der) == Signature(r, s)


def test_parse_and_verify_mainnet_signature():
    # Input 0 of the "Programming Bitcoin" chapter 7 example transaction
    pubkey = parse_public_key(
        bytes.fromhex("0349fc4e631e3624a545de3f89f5d8684c7b8138bd94bdd531d2e213bf016b278a")
    )
    assert pubkey is not None
    der = bytes.fromhex(
        "3045022100ed81ff192e75a3fd2304004dcadb746fa5e24c5031ccfcf21320b0277457c98f"
        "02207a986d955c6e0cb35d446a89d3f56100f4d7f67801c31967743a9c8e10615bed"
    )
    z = 0x27E0C5994DEC7824E56DEC6B2FCB342EB7CDB0D0957C2FCE9882F715E85D81A6
    sig = Signature.parse(der)
    assert verify(pubkey, z.to_bytes(32, "big"), sig)
    assert not verify(pubkey, (z + 1).to_bytes(32, "big"), sig)
    assert verify(pubkey, z.to_bytes(32, "big"), Signature(sig.r, N - sig.s))  # any S verifies
    assert sig.der() == der


@pytest.mark.parametrize("r, s", [(-1, 1), (1, 2**256)])
def test_der_rejects_out_of_range(r, s):
    with pytest.raises(ValueError):
        Signature(r, s).der()


def _with(der: bytes, index: int, value: int) -> bytes:
    return der[:index] + bytes((value,)) + der[index + 1 :]


@pytest.mark.parametrize(
    "der, reason",
    [
        (b"", "too short"),
        (BOOK_DER + b"\x01", "trailing sighash byte left on"),
        (_with(BOOK_DER, 0, 0x31), "wrong SEQUENCE tag"),
        (_with(BOOK_DER, 1, 0x43), "SEQUENCE length mismatch"),
        (_with(BOOK_DER, 2, 0x03), "wrong INTEGER tag for r"),
        (_with(BOOK_DER, 3, 0x21), "r length runs into s"),
        (_with(BOOK_DER, 3, 0x00), "zero-length r"),
        (bytes.fromhex("30080202000102020001"), "unnecessary zero padding"),
        (bytes.fromhex("3006020181020101"), "negative r"),
        (bytes.fromhex("30080201010201010000"), "trailing bytes after s"),
    ],
)
def test_parse_rejects_malformed(der, reason):
    with pytest.raises(ValueError):
        Signature.parse(der)


def test_parse_lax_reads_strict_der_the_same():
    assert Signature.parse_lax(BOOK_DER) == BOOK_SIG


@pytest.mark.parametrize(
    ("der", "expected"),
    [
        ("3081060201010201 01", (1, 1)),  # long-form SEQUENCE length
        ("3005020101020101", (1, 1)),  # wrong SEQUENCE length: ignored
        ("30080202000102020001", (1, 1)),  # zero-padded integers
        ("3006020181020101", (0x81, 1)),  # "negative" r: read as unsigned
        ("300702810101020101", (1, 1)),  # long-form INTEGER length
        ("3006020101020101ffff", (1, 1)),  # bytes after s: ignored
        ("30050200020101", (0, 1)),  # empty r: zero, which never verifies
        (f"3026022100{N:064x}020101", (0, 0)),  # r >= N: the never-valid (0, 0)
    ],
)
def test_parse_lax_accepts_pre_bip66_encodings(der, expected):
    # Valid before BIP 66 made strict DER consensus (block 363,725), so old blocks hold them.
    sig = Signature.parse_lax(bytes.fromhex(der.replace(" ", "")))
    assert (sig.r, sig.s) == expected


@pytest.mark.parametrize(
    "der",
    ["", "31060201010201 01", "30", "3006030101020101", "3006020901020101", "300a0284010000000101"],
    ids=["empty", "SEQUENCE tag", "no length", "INTEGER tag", "r past the end", "4 length bytes"],
)
def test_parse_lax_rejects_unparsable(der):
    with pytest.raises(ValueError):
        Signature.parse_lax(bytes.fromhex(der.replace(" ", "")))
