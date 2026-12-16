"""Tests specific to secp256k1: the base field, ECDSA verification, SEC and addresses.

Typical usage example:

    uv run pytest tests/test_secp256k1.py
"""

import pytest

from btc.ecc.constants import GX, GY, N, P
from btc.ecc.secp256k1 import G, S256Field, S256Point
from btc.ecc.signature import Signature

INF = S256Point(None, None)


# --- field -------------------------------------------------------------------


def test_field_ops_stay_in_subclass():
    a = S256Field(5)
    assert type(a + a) is S256Field
    assert type(-a) is S256Field
    assert type(a**3) is S256Field


def test_sqrt():
    y = S256Field(GY)
    root = (y * y).sqrt()
    assert root in (y, -y)


def test_sqrt_of_non_residue_raises():
    # -1 is not a square mod P because P % 4 == 3
    with pytest.raises(ValueError):
        S256Field(P - 1).sqrt()


# --- group -------------------------------------------------------------------


def test_generator_order():
    assert N * G == INF
    assert (N + 1) * G == G
    assert (N - 1) * G == S256Point(GX, P - GY)


def test_negative_scalar():
    assert -1 * G == -G
    assert -5 * G + 5 * G == INF


# --- ECDSA verify ------------------------------------------------------------

PUBKEY = S256Point(
    0x887387E452B8EACC4ACFDE10D9AAF7F6D9A0F975AABB10D006E4DA568744D06C,
    0x61DE6D95231CD89026E286DF3B6AE4A894A3378E393E93A0F45B666329A0AE34,
)


@pytest.mark.parametrize(
    "z, r, s",
    [
        (
            0xEC208BAA0FC1C19F708A9CA96FDEFF3AC3F230BB4A7BA4AEDE4942AD003C0F60,
            0xAC8D1C87E51D0D441BE8B3DD5B05C8795B48875DFFE00B7FFCFAC23010D3A395,
            0x068342CEFF8935EDEDD102DD876FFD6BA72D6A427A3EDB13D26EB0781CB423C4,
        ),
        (
            0x7C076FF316692A3D7EB3C3BB0F8B1488CF72E1AFCD929E29307032997A838A3D,
            0x00EFF69EF2B1BD93A66ED5219ADD4FB51E11A840F404876325A1E8FFE0529A2C,
            0xC7207FEE197D27C618AEA621406F6BF5EF6FCA38681D82B2F06FDDBDCE6FEAB6,
        ),
    ],
)
def test_verify(z, r, s):
    assert PUBKEY.verify(z, Signature(r, s))
    assert not PUBKEY.verify(z + 1, Signature(r, s))


@pytest.mark.parametrize("r, s", [(0, 1), (1, 0), (N, 1), (1, N)])
def test_verify_rejects_out_of_range(r, s):
    assert not PUBKEY.verify(1, Signature(r, s))


# --- SEC ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "secret, compressed, sec_hex",
    [
        (
            5000,
            False,
            (
                "04ffe558e388852f0120e46af2d1b370f85854a8eb0841811ece0e3e03d282d57c"
                "315dc72890a4f10a1481c031b03b351b0dc79901ca18a00cf009dbdb157a1d10"
            ),
        ),
        (
            5001,
            True,
            "0357a4f368868a8a6d572991e484e664810ff14c05c0fa023275251151fe0e53d1",
        ),
        (
            2019**5,
            True,
            "02933ec2d2b111b92737ec12f1c5d20f3233a0ad21cd8b36d0bca7a0cfa5cb8701",
        ),
    ],
)
def test_sec_round_trip(secret, compressed, sec_hex):
    point = secret * G
    assert point.sec(compressed).hex() == sec_hex
    assert S256Point.parse(bytes.fromhex(sec_hex)) == point


@pytest.mark.parametrize("secret", range(1, 20))
def test_parse_compressed_picks_right_parity(secret):
    point = secret * G
    assert S256Point.parse(point.sec(compressed=True)) == point


@pytest.mark.parametrize(
    "sec",
    [
        b"",
        b"\x05" + bytes(32),
        b"\x02" + bytes(31),
        b"\x04" + bytes(63),
        (G.sec() + b"\x00"),
    ],
)
def test_parse_rejects_malformed(sec):
    with pytest.raises(ValueError):
        S256Point.parse(sec)


def test_infinity_has_no_sec():
    with pytest.raises(ValueError):
        INF.sec()


# --- addresses ---------------------------------------------------------------


@pytest.mark.parametrize(
    "secret, compressed, testnet, address",
    [
        (5002, False, True, "mmTPbXQFxboEtNRkwfh6K51jvdtHLxGeMA"),
        (2020**5, True, True, "mopVkxp8UhXqRYbCYJsbeE1h1fiF64jcoH"),
        (0x12345DEADBEEF, True, False, "1F1Pn2y6pDb68E5nYJJeba4TLg2U7B6KF1"),
    ],
)
def test_address(secret, compressed, testnet, address):
    assert (secret * G).address(compressed, testnet) == address
