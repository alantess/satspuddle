"""Tests for blocks, headers and Merkle roots: the genesis header, then whole blocks
checked against the live node (BTC_RPC_* env vars); those never skip, so without a
reachable node they fail.

Typical usage example:

    uv run pytest tests/test_block.py
"""

from dataclasses import replace

import pytest
from node import node_call

from btc.block.block import Block, BlockHeader, bits_to_target
from btc.block.constants import MAX_TARGET
from btc.hash.hashes import double_sha256
from btc.hash.merkle import compute_merkle_root

GENESIS_HEADER = bytes.fromhex(
    "0100000000000000000000000000000000000000000000000000000000000000000000003ba3edfd7a7b12b2"
    "7ac72c3e67768f617fc81bc3888a51323a9fb8aa4b1e5e4a29ab5f49ffff001d1dac2b7c"
)
GENESIS_HASH = "000000000019d6689c085ae165831e934ff763ae46a2a6c172b3f1b60a8ce26f"


def test_genesis_header_round_trips_and_hashes():
    header = BlockHeader.deserialize(GENESIS_HEADER)
    assert header.serialize() == GENESIS_HEADER
    assert header.id() == GENESIS_HASH
    assert header.hash_prev_block == bytes(32)
    assert (header.version, header.time, header.bits, header.nonce) == (
        1, 1231006505, 0x1D00FFFF, 2083236893,
    )  # fmt: skip
    assert header.target == MAX_TARGET
    assert header.difficulty == 1.0


def test_header_rejects_bad_fields():
    with pytest.raises(ValueError, match="block header must be 80 bytes, got 79"):
        BlockHeader.deserialize(GENESIS_HEADER[:-1])
    header = BlockHeader.deserialize(GENESIS_HEADER)
    with pytest.raises(ValueError, match="hash_prev_block must be 32 bytes"):
        replace(header, hash_prev_block=bytes(31))
    with pytest.raises(ValueError, match="nonce must be in"):
        replace(header, nonce=2**32)


@pytest.mark.parametrize(
    ("bits", "target"), [(0x05009234, 0x92340000), (0x01123456, 0x12), (0x01003456, 0)]
)
def test_bits_to_target(bits, target):  # vectors from Core's arith_uint256_tests
    assert bits_to_target(bits) == target


@pytest.mark.parametrize("bits", [0x04923456, 0xFF123456], ids=["negative", "overflow"])
def test_bits_to_target_rejects_invalid(bits):
    with pytest.raises(ValueError):
        bits_to_target(bits)


def test_zero_target_has_no_difficulty():
    header = replace(BlockHeader.deserialize(GENESIS_HEADER), bits=0x01003456)
    with pytest.raises(ValueError, match="zero target"):
        _ = header.difficulty


HASHES = [bytes([i]) * 32 for i in (1, 2, 3)]


def test_merkle_root_small_trees():
    assert compute_merkle_root([]) == (bytes(32), False)
    assert compute_merkle_root(HASHES[:1]) == (HASHES[0], False)
    assert compute_merkle_root(HASHES[:2]) == (double_sha256(HASHES[0] + HASHES[1]), False)


def test_merkle_root_flags_duplicated_tail():  # CVE-2012-2459: same root, flagged mutated
    root, mutated = compute_merkle_root(HASHES)
    assert not mutated
    assert compute_merkle_root([*HASHES, HASHES[-1]]) == (root, True)


@pytest.mark.parametrize("height", [170, 481_824])  # first P2PKH spend; first SegWit block
def test_block_matches_node(height):
    block_hash = node_call("getblockhash", height)
    raw = bytes.fromhex(node_call("getblock", block_hash, 0))
    info = node_call("getblock", block_hash, 1)

    block = Block.deserialize(raw)
    assert block.serialize() == raw
    assert block.id() == block_hash
    assert [tx.id() for tx in block.transactions] == info["tx"]
    assert (block.size(), block.base_size(), block.weight()) == (
        info["size"], info["strippedsize"], info["weight"],
    )  # fmt: skip
    assert block.has_valid_merkle_root
    assert not replace(block, transactions=block.transactions[:-1]).has_valid_merkle_root

    with pytest.raises(ValueError, match="Extra bytes after block"):
        Block.deserialize(raw + b"\x00")
