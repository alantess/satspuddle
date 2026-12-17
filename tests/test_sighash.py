"""Tests for legacy signature hashes, using Bitcoin Core's sighash.json.

tests/data/sighash.json is Core's file from v31.1 (src/test/data, MIT licence): random
transactions and scripts (with OP_CODESEPARATORs) signed under random int32 hash types,
covering every combination of ALL, NONE, SINGLE and ANYONECANPAY.

Typical usage example:

    uv run pytest tests/test_sighash.py
"""

import json
from pathlib import Path

import pytest

from btc.script.script import Script
from btc.tx.constants import SIGHASH_ALL, SIGHASH_SINGLE
from btc.tx.parser import parse_transaction
from btc.tx.sighash import legacy_sighash
from btc.tx.transaction import Outpoint, Transaction, TxIn, TxOut

VECTORS = Path(__file__).parent / "data" / "sighash.json"

# Programming Bitcoin's chapter 7 example: mainnet tx 452c629d...ee03, a P2PKH spend.
BOOK_TX = (
    "0100000001813f79011acb80925dfe69b3def355fe914bd1d96a3f5f71bf8303c6a989c7d1000000006b"
    "483045022100ed81ff192e75a3fd2304004dcadb746fa5e24c5031ccfcf21320b0277457c98f02207a98"
    "6d955c6e0cb35d446a89d3f56100f4d7f67801c31967743a9c8e10615bed01210349fc4e631e3624a545"
    "de3f89f5d8684c7b8138bd94bdd531d2e213bf016b278afeffffff02a135ef01000000001976a914bc3b"
    "654dca7e56b04dca18f2566cdaf02e8d9ada88ac99c39800000000001976a9141c4bc762dd5423e33216"
    "6702cb75f40df79fea1288ac19430600"
)
BOOK_PREV_SCRIPT = Script(bytes.fromhex("76a914a802fc56c704ce87c42d7c92eb75e7896bdc41ae88ac"))
BOOK_Z = 0x27E0C5994DEC7824E56DEC6B2FCB342EB7CDB0D0957C2FCE9882F715E85D81A6


def _load() -> list:
    rows = json.loads(VECTORS.read_text())[1:]  # the first row names the columns
    return [pytest.param(*row, id=str(i)) for i, row in enumerate(rows)]


CASES = _load()


def test_all_vectors_load():
    assert len(CASES) == 500


@pytest.mark.parametrize(("raw_tx", "script", "index", "hash_type", "expected"), CASES)
def test_core_sighash_vectors(raw_tx, script, index, hash_type, expected):
    tx = parse_transaction(raw_tx)
    digest = legacy_sighash(tx, index, Script(bytes.fromhex(script)), hash_type)
    assert digest[::-1].hex() == expected  # Core prints a uint256 reversed


def test_mainnet_p2pkh_sighash():
    digest = legacy_sighash(parse_transaction(BOOK_TX), 0, BOOK_PREV_SCRIPT, SIGHASH_ALL)
    assert int.from_bytes(digest, "big") == BOOK_Z


def _two_in_one_out() -> Transaction:
    inputs = tuple(TxIn(Outpoint(bytes([i + 1]) * 32, 0), Script()) for i in range(2))
    return Transaction(1, inputs, (TxOut(1_000, Script(b"\x51")),), locktime=0)


def test_single_without_its_output_signs_the_number_one():
    # The SIGHASH_SINGLE bug: input 1 has no output 1, so the "hash" is a constant.
    digest = legacy_sighash(_two_in_one_out(), 1, Script(), SIGHASH_SINGLE)
    assert digest[::-1].hex() == "00" * 31 + "01"


def test_input_index_must_exist():
    with pytest.raises(IndexError, match="input 2 of a 2-input transaction"):
        legacy_sighash(_two_in_one_out(), 2, Script(), SIGHASH_ALL)
