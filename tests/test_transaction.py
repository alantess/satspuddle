"""Tests for the transaction classes: validation, fee, verify, txids and weight.

Typical usage example:

    uv run pytest tests/test_transaction.py
"""

from dataclasses import replace

import pytest

from btc.hash.hashes import double_sha256
from btc.script.script import Script, ScriptWitness
from btc.tx.transaction import NULL_OUTPOINT, CoinbaseInput, Outpoint, Transaction, TxIn, TxOut

SPEND = TxIn(Outpoint(bytes.fromhex("ab" * 32), 0), script_sig=Script(b"\x00"))
OUT = TxOut(value=5_000_000_000, script_pubkey=Script(b"\x51"))


def test_coinbase_input_carries_null_outpoint():
    cb = CoinbaseInput(coinbase=b"\x03\x01\x02\x03")
    assert cb.previous_output == NULL_OUTPOINT
    assert cb.previous_output.is_null
    assert cb.sequence == 0xFFFFFFFF


@pytest.mark.parametrize("size", [0, 1, 101])
def test_coinbase_script_size_limits(size):
    with pytest.raises(ValueError, match="coinbase script"):
        CoinbaseInput(coinbase=bytes(size))


@pytest.mark.parametrize("size", [2, 100])
def test_coinbase_script_size_bounds_are_inclusive(size):
    assert len(CoinbaseInput(coinbase=bytes(size)).coinbase) == size


def test_txin_rejects_null_outpoint():
    with pytest.raises(ValueError, match="CoinbaseInput"):
        TxIn(NULL_OUTPOINT, script_sig=Script(b""))


def test_is_coinbase():
    coinbase_tx = Transaction(1, (CoinbaseInput(b"\x01\x00"),), (OUT,), 0)
    normal_tx = Transaction(2, (SPEND,), (OUT,), 0)
    assert coinbase_tx.is_coinbase
    assert not normal_tx.is_coinbase


def test_coinbase_input_must_be_the_only_input():
    with pytest.raises(ValueError, match="exactly one input"):
        Transaction(1, (CoinbaseInput(b"\x01\x00"), SPEND), (OUT,), 0)


def test_outpoint_is_null_needs_both_parts():
    assert not Outpoint(bytes(32), 0).is_null
    assert not Outpoint(bytes.fromhex("ab" * 32), 0xFFFFFFFF).is_null


def test_counts_and_script_sizes_follow_the_data():
    tx = Transaction(2, (SPEND, SPEND), (OUT, OUT, OUT), 0)
    assert tx.tx_in_count == 2
    assert tx.tx_out_count == 3
    assert SPEND.script_bytes == 1
    assert OUT.script_bytes == 1
    assert CoinbaseInput(b"\x03\x01\x02\x03").script_bytes == 4


def test_txid_must_be_32_bytes():
    with pytest.raises(ValueError, match="txid"):
        Outpoint(bytes(31), 0)


@pytest.mark.parametrize(
    "build",
    [
        lambda: Outpoint(bytes(32), 2**32),
        lambda: Outpoint(bytes(32), -1),
        lambda: TxIn(SPEND.previous_output, Script(b""), sequence=2**32),
        lambda: CoinbaseInput(b"\x01\x00", sequence=-1),
        lambda: TxOut(2**63, Script(b"")),
        lambda: Transaction(2**31, (SPEND,), (OUT,), 0),
        lambda: Transaction(2, (SPEND,), (OUT,), 2**32),
    ],
    ids=[
        "index>u32",
        "index<0",
        "sequence>u32",
        "sequence<0",
        "value>i64",
        "version>i32",
        "locktime>u32",
    ],
)
def test_fixed_width_fields_are_range_checked(build):
    with pytest.raises(ValueError, match="must be in"):
        build()


def test_version_is_signed():
    assert Transaction(-1, (SPEND,), (OUT,), 0).version == -1


# --- fee ---------------------------------------------------------------------


def test_fee_is_inputs_minus_outputs():
    tx = Transaction(
        2,
        (SPEND, SPEND),
        (TxOut(700, Script(b"")), TxOut(200, Script(b"")), TxOut(50, Script(b""))),
        0,
    )
    assert tx.fee([600, 400]) == 1_000 - 950


def test_fee_with_more_outputs_than_inputs_counts_every_output():
    tx = Transaction(2, (SPEND,), (TxOut(1_154, Script(b"")), TxOut(443_230, Script(b""))), 0)
    assert tx.fee([445_000]) == 445_000 - 1_154 - 443_230


def test_fee_can_be_zero():
    assert Transaction(1, (SPEND,), (TxOut(1_000, Script(b"")),), 0).fee([1_000]) == 0


def test_fee_needs_one_value_per_input():
    tx = Transaction(2, (SPEND, SPEND), (OUT,), 0)
    with pytest.raises(ValueError, match="expected 2 input values, got 1"):
        tx.fee([OUT.value])


def test_coinbase_has_no_fee():
    tx = Transaction(1, (CoinbaseInput(b"\x01\x00"),), (OUT,), 0)
    with pytest.raises(ValueError, match="coinbase"):
        tx.fee([])


# --- verify --------------------------------------------------------------------


def _spends(n: int) -> tuple[TxIn, ...]:
    return tuple(TxIn(Outpoint(bytes([i + 1]) * 32, 0), script_sig=Script(b"")) for i in range(n))


@pytest.fixture
def inputs_valid(monkeypatch):
    """Stand in for script checking, which isn't written yet: every input passes."""
    calls: list[tuple[int, TxOut]] = []

    def fake_verify_input(self, index, prev_output):
        calls.append((index, prev_output))
        return True

    monkeypatch.setattr(Transaction, "verify_input", fake_verify_input)
    return calls


def test_verify_checks_each_input_against_the_output_it_spends(inputs_valid):
    prev = [TxOut(600, Script(b"\x51")), TxOut(400, Script(b"\x52"))]
    tx = Transaction(2, _spends(2), (TxOut(900, Script(b"")),), 0)
    assert tx.verify(prev)
    assert inputs_valid == [(0, prev[0]), (1, prev[1])]


def test_verify_accepts_zero_fee(inputs_valid):
    tx = Transaction(1, _spends(1), (TxOut(1_000, Script(b"")),), 0)
    assert tx.verify([TxOut(1_000, Script(b""))])


def test_verify_rejects_spending_more_than_the_inputs_hold(inputs_valid):
    tx = Transaction(2, _spends(2), (TxOut(1_001, Script(b"")),), 0)
    assert not tx.verify([TxOut(600, Script(b"")), TxOut(400, Script(b""))])
    assert inputs_valid == []  # rejected before any script is run


def test_verify_fails_if_any_input_fails(monkeypatch):
    monkeypatch.setattr(Transaction, "verify_input", lambda self, index, prev_output: index != 1)
    tx = Transaction(2, _spends(3), (TxOut(1, Script(b"")),), 0)
    assert not tx.verify([TxOut(1, Script(b""))] * 3)


def test_verify_needs_one_previous_output_per_input():
    tx = Transaction(2, _spends(2), (TxOut(1, Script(b"")),), 0)
    with pytest.raises(ValueError, match="expected 2 previous outputs, got 1"):
        tx.verify([TxOut(5, Script(b""))])


def test_verify_rejects_coinbase():
    tx = Transaction(1, (CoinbaseInput(b"\x01\x00"),), (OUT,), 0)
    with pytest.raises(ValueError, match="coinbase"):
        tx.verify([])


def test_verify_input_is_not_written_yet():
    tx = Transaction(2, _spends(1), (TxOut(1, Script(b"")),), 0)
    with pytest.raises(NotImplementedError):
        tx.verify([TxOut(5, Script(b""))])


def _tx(*inputs: TxIn) -> Transaction:
    return Transaction(version=2, inputs=inputs, outputs=(OUT,), locktime=0)


def test_wtxid_equals_txid_without_witnesses():
    tx = _tx(SPEND)
    assert tx.wtxid() == tx.id()
    assert tx.witness_hash() == tx.hash()


def test_witness_changes_the_wtxid_but_not_the_txid():
    legacy = _tx(SPEND)
    segwit = _tx(replace(SPEND, witness=ScriptWitness((b"\x01\x02",))))
    assert segwit.id() == legacy.id()
    assert segwit.wtxid() != legacy.wtxid()
    assert segwit.wtxid() == double_sha256(segwit.serialized())[::-1].hex()


def test_legacy_weight_is_four_times_size():
    tx = _tx(SPEND)
    assert tx.size() == len(tx.serialized_legacy())
    assert tx.weight() == 4 * tx.size()
    assert tx.vsize() == tx.size()


def test_witness_bytes_weigh_one_unit_each():
    tx = _tx(replace(SPEND, witness=ScriptWitness((b"\x01\x02",))))
    base = len(tx.serialized_legacy())
    # marker + flag (2) + item count (1) + item length (1) + item (2)
    assert tx.size() == base + 6
    assert tx.weight() == 4 * base + 6


def test_vsize_rounds_up():
    tx = _tx(replace(SPEND, witness=ScriptWitness((b"\x01\x02",))))
    assert tx.weight() % 4 != 0
    assert tx.vsize() == tx.weight() // 4 + 1


def test_repr_lists_inputs_and_outputs_with_even_indentation():
    tx = _tx(SPEND, SPEND)
    lines = repr(tx).splitlines()
    assert lines[0] == "Transaction("
    assert lines[1] == f"    txid={tx.id()},"
    assert "\t" not in repr(tx)
    assert sum(line.startswith("        TxIn(") for line in lines) == 2
    assert sum(line.startswith("        TxOut(") for line in lines) == 1
    assert lines[-1] == ")"
