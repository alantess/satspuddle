"""Tests for private keys: RFC 6979 deterministic k, signing and WIF.

Typical usage example:

    uv run pytest tests/test_keys.py
"""

import random
from hashlib import sha256

import pytest

from btc.ecc.constants import N
from btc.ecc.keys import PrivateKey


def _z(message: str) -> int:
    return int.from_bytes(sha256(message.encode()).digest(), "big")


# RFC 6979 secp256k1/SHA-256 vectors, as used by bitcoinjs and python-ecdsa
@pytest.mark.parametrize(
    "secret, message, k",
    [
        (
            1,
            "Satoshi Nakamoto",
            0x8F8A276C19F4149656B280621E358CCE24F5F52542772691EE69063B74F15D15,
        ),
        (
            1,
            "All those moments will be lost in time, like tears in rain. Time to die...",
            0x38AA22D72376B4DBC472E06C3BA403EE0A394DA63FC58D88686C611ABA98D6B3,
        ),
        (
            N - 1,
            "Satoshi Nakamoto",
            0x33A19B60E25FB6F4435AF53A3D42D493644827367E6453928554F43E49AA6F90,
        ),
        (
            0xF8B8AF8CE3C7CCA5E300D33939540C10D45CE001B8F252BFBC57BA0342904181,
            "Alan Turing",
            0x525A82B70E67874398067543FD84C83D30C175FDC45FDEEE082FE13B1D7CFDF1,
        ),
    ],
)
def test_deterministic_k(secret, message, k):
    assert PrivateKey(secret).deterministic_k(_z(message)) == k


def test_deterministic_k_reduces_z_mod_n():
    key = PrivateKey(12345)
    assert key.deterministic_k(N + 7) == key.deterministic_k(7)


# --- signing -----------------------------------------------------------------

_rng = random.Random(6979)
SIGN_CASES = [(_rng.randrange(1, N), _rng.randrange(2**256)) for _ in range(5)]


@pytest.mark.parametrize("secret, z", SIGN_CASES, ids=[f"random{i}" for i in range(5)])
def test_sign(secret, z):
    pk = PrivateKey(secret)
    sig = pk.sign(z)
    assert pk.point.verify(z, sig)


# --- WIF ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "secret, compressed, testnet, expected",
    [
        (2**256 - 2**199, True, False, "L5oLkpV3aqBJ4BgssVAsax1iRa77G5CVYnv9adQ6Z87te7TyUdSC"),
        (2**256 - 2**201, False, True, "93XfLeifX7Jx7n7ELGMAf1SUR6f9kgQs8Xke8WStMwUtrDucMzn"),
        (
            0x0DBA685B4511DBD3D368E5C4358A1277DE9486447AF7B3604A69B8D9D8B7889D,
            False,
            False,
            "5HvLFPDVgFZRK9cd4C5jcWki5Skz6fmKqi1GQJf5ZoMofid2Dty",
        ),
        (
            0x1CCA23DE92FD1862FB5B76E5F4F50EB082165E5191E116C18ED1A6B24BE6A53F,
            True,
            True,
            "cNYfWuhDpbNM1JWc3c6JTrtrFVxU4AGhUKgw5f93NP2QaBqmxKkg",
        ),
    ],
    ids=[
        "mainnet-compressed",
        "testnet-uncompressed",
        "mainnet-uncompressed",
        "testnet-compressed",
    ],
)
def test_wif(secret, compressed, testnet, expected):
    assert PrivateKey(secret).wif(compressed=compressed, testnet=testnet) == expected
