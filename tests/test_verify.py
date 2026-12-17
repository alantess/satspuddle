"""Live checks: inputs of real mainnet blocks verify against the outputs they spend.

The node's getblock (verbosity 3) gives each input's prevout, so one call per block is
enough. Only legacy and P2SH inputs (no witness) are checked: SegWit and Taproot aren't
written yet. Pure-Python ECDSA takes ~13 ms a signature, so each block is sampled. These
tests need the node (BTC_RPC_* env vars) and never skip.

Typical usage example:

    uv run pytest tests/test_verify.py
"""

from dataclasses import replace
from typing import Any

import pytest
from node import node_call

from btc.script.flags import ScriptFlags
from btc.script.script import Script, ScriptWitness
from btc.tx import verify
from btc.tx.parser import parse_transaction
from btc.tx.transaction import CoinbaseInput, Outpoint, Transaction, TxIn, TxOut
from btc.tx.verify import verify_input, verify_transaction
from btc.utils.helpers import btc_to_sats

SAMPLE = 40  # legacy inputs per block

BLOCKS = {
    170: "first payment: a P2PK spend",
    200_000: "before BIP 66: lax DER signatures allowed",
    300_000: "P2PKH only",
    481_824: "SegWit activation: P2SH spends; DERSIG, CLTV, CSV, NULLDUMMY on",
}


def script_flags_at(height: int) -> ScriptFlags:
    """The soft forks in force at a mainnet height, like Core's GetBlockScriptFlags.

    Core leaves P2SH, WITNESS and TAPROOT on for every block but two exceptions (not
    tested here); the others start at their activation heights.
    """
    flags = ScriptFlags.P2SH | ScriptFlags.WITNESS | ScriptFlags.TAPROOT
    for start, flag in (
        (363_725, ScriptFlags.DERSIG),  # BIP 66
        (388_381, ScriptFlags.CHECKLOCKTIMEVERIFY),  # BIP 65
        (419_328, ScriptFlags.CHECKSEQUENCEVERIFY),  # BIP 112
        (481_824, ScriptFlags.NULLDUMMY),  # BIP 147, with SegWit
    ):
        if height >= start:
            flags |= flag
    return flags


def _get_block(height: int) -> dict[str, Any]:
    return node_call("getblock", node_call("getblockhash", height), 3)  # 3: with prevouts


def legacy_inputs(block: dict[str, Any]) -> list[tuple[Transaction, int, TxOut]]:
    """The first SAMPLE inputs without a witness, each with the output it spends."""
    found = []
    for ref in block["tx"][1:]:  # the coinbase spends nothing
        tx = parse_transaction(ref["hex"])
        for index, (tx_in, vin) in enumerate(zip(tx.inputs, ref["vin"], strict=True)):
            if tx_in.witness:
                continue
            prevout = vin["prevout"]
            script = Script(bytes.fromhex(prevout["scriptPubKey"]["hex"]))
            found.append((tx, index, TxOut(btc_to_sats(prevout["value"]), script)))
            if len(found) == SAMPLE:
                return found
    return found


@pytest.mark.parametrize("height", list(BLOCKS), ids=[f"block-{h}" for h in BLOCKS])
def test_legacy_inputs_verify(height):
    flags = script_flags_at(height)
    for tx, index, prev_output in legacy_inputs(_get_block(height)):
        assert verify_input(tx, index, prev_output, flags), f"{tx.id()}:{index}"


def test_tampered_spend_fails():
    tx, index, prev_output = legacy_inputs(_get_block(170))[0]
    paid_more = replace(tx, outputs=(replace(tx.outputs[0], value=tx.outputs[0].value + 1),))
    assert not verify_input(paid_more, index, prev_output)  # the signature covers the outputs
    other_lock = replace(prev_output, script_pubkey=Script(b"\x00"))
    assert not verify_input(tx, index, other_lock)


# --- verify_transaction / verify_input without the node ---------------------------------

OUT = TxOut(5_000, Script(b"\x51"))


def _spends(n: int) -> tuple[TxIn, ...]:
    return tuple(TxIn(Outpoint(bytes([i + 1]) * 32, 0), script_sig=Script(b"")) for i in range(n))


@pytest.fixture
def inputs_valid(monkeypatch):
    """Record the inputs verify_transaction checks, passing them all, to test its own logic."""
    calls: list[tuple[int, TxOut]] = []

    def fake_verify_input(tx, index, prev_output, flags):
        calls.append((index, prev_output))
        return True

    monkeypatch.setattr(verify, "verify_input", fake_verify_input)
    return calls


def test_verify_checks_each_input_against_the_output_it_spends(inputs_valid):
    prev = [TxOut(600, Script(b"\x51")), TxOut(400, Script(b"\x52"))]
    tx = Transaction(2, _spends(2), (TxOut(900, Script(b"")),), 0)
    assert verify_transaction(tx, prev)
    assert inputs_valid == [(0, prev[0]), (1, prev[1])]


def test_verify_accepts_zero_fee(inputs_valid):
    tx = Transaction(1, _spends(1), (TxOut(1_000, Script(b"")),), 0)
    assert verify_transaction(tx, [TxOut(1_000, Script(b""))])


def test_verify_rejects_spending_more_than_the_inputs_hold(inputs_valid):
    tx = Transaction(2, _spends(2), (TxOut(1_001, Script(b"")),), 0)
    assert not verify_transaction(tx, [TxOut(600, Script(b"")), TxOut(400, Script(b""))])
    assert inputs_valid == []  # rejected before any script is run


def test_verify_fails_if_any_input_fails():
    tx = Transaction(2, _spends(3), (TxOut(1, Script(b"")),), 0)
    anyone, no_one = TxOut(1, Script(b"\x51")), TxOut(1, Script(b"\x00"))  # OP_1, OP_0
    assert verify_transaction(tx, [anyone] * 3)
    assert not verify_transaction(tx, [anyone, no_one, anyone])


def test_verify_needs_one_previous_output_per_input():
    tx = Transaction(2, _spends(2), (TxOut(1, Script(b"")),), 0)
    with pytest.raises(ValueError, match="expected 2 previous outputs, got 1"):
        verify_transaction(tx, [TxOut(5, Script(b""))])


def test_verify_rejects_coinbase():
    tx = Transaction(1, (CoinbaseInput(b"\x01\x00"),), (OUT,), 0)
    with pytest.raises(ValueError, match="coinbase"):
        verify_transaction(tx, [])


def test_verify_input_runs_the_scripts():
    tx = Transaction(2, _spends(1), (TxOut(1, Script(b"")),), 0)
    assert verify_input(tx, 0, TxOut(5, Script(b"\x51")))  # OP_1: anyone can spend it
    assert not verify_input(tx, 0, TxOut(5, Script(b"\x6a")))  # OP_RETURN: no one can
    with pytest.raises(IndexError, match="input 1 of 1"):
        verify_input(tx, 1, TxOut(5, Script(b"\x51")))


def test_verify_input_rejects_coinbase_input():
    tx = Transaction(1, (CoinbaseInput(b"\x01\x00"),), (OUT,), 0)
    with pytest.raises(ValueError, match="coinbase input spends no output"):
        verify_input(tx, 0, OUT)


def test_witness_spends_are_not_written_yet():
    witness = ScriptWitness((b"\x30" * 71, b"\x02" * 33))
    tx_in = TxIn(Outpoint(b"\x01" * 32, 0), Script(), witness=witness)
    tx = Transaction(2, (tx_in,), (OUT,), 0)
    with pytest.raises(NotImplementedError, match="witness v0"):
        verify_input(tx, 0, TxOut(5, Script.p2wpkh(b"\xaa" * 20)))
