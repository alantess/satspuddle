"""Tests for the hash functions and Base58.

Typical usage example:

    uv run pytest tests/test_hashes.py
"""

import pytest

from btc.hash import base58
from btc.hash.hashes import double_sha256, hash160, sha256


def test_sha256():
    assert sha256(b"").hex() == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


def test_double_sha256():
    assert double_sha256(b"hello").hex() == (
        "9595c9df90075148eb06860365df33584b75bff782a510c6cd4883a419833d50"
    )


def test_hash160_of_genesis_pubkey():
    pubkey = bytes.fromhex(
        "04678afdb0fe5548271967f1a67130b7105cd6a828e03909a67962e0ea1f61deb6"
        "49f6bc3f4cef38c4f35504e51ec112de5c384df7ba0b8d578a4c702b6bf11d5f"
    )
    assert hash160(pubkey).hex() == "62e907b15cbf27d5425399ebf6f0fb50ebb88f18"


# --- base58 ------------------------------------------------------------------


@pytest.mark.parametrize(
    "hex_, encoded",
    [
        ("", ""),
        ("00", "1"),
        ("000001", "112"),
        (
            "7c076ff316692a3d7eb3c3bb0f8b1488cf72e1afcd929e29307032997a838a3d",
            "9MA8fRQrT4u8Zj8ZRd6MAiiyaxb2Y1CMpvVkHQu5hVM6",
        ),
        (
            "eff69ef2b1bd93a66ed5219add4fb51e11a840f404876325a1e8ffe0529a2c",
            "4fE3H2E6XMp4SsxtwinF7w9a34ooUrwWe4WsW1458Pd",
        ),
    ],
)
def test_base58_round_trip(hex_, encoded):
    assert base58.encode(bytes.fromhex(hex_)) == encoded
    assert base58.decode(encoded).hex() == hex_


@pytest.mark.parametrize("bad", ["0", "O", "I", "l", "abc!"])
def test_base58_rejects_invalid_characters(bad):
    with pytest.raises(ValueError):
        base58.decode(bad)


GENESIS_ADDRESS = "1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa"


def test_base58check_genesis_address():
    payload = base58.decode_checksum(GENESIS_ADDRESS)
    assert payload.hex() == "00" + "62e907b15cbf27d5425399ebf6f0fb50ebb88f18"
    assert base58.encode_checksum(payload) == GENESIS_ADDRESS


@pytest.mark.parametrize("bad", [GENESIS_ADDRESS[:-1] + "b", "1", ""])
def test_base58check_rejects_bad_checksum(bad):
    with pytest.raises(ValueError):
        base58.decode_checksum(bad)
