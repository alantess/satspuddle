import pytest

from btc.tx.transaction import NULL_OUTPOINT, CoinbaseInput, Outpoint, Transaction, TxIn, TxOut

SPEND = TxIn(Outpoint(bytes.fromhex("ab" * 32), 0), script_sig=b"\x00")
OUT = TxOut(value=5_000_000_000, script_pubkey=b"\x51")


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
        TxIn(NULL_OUTPOINT, script_sig=b"")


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
        lambda: TxIn(SPEND.previous_output, b"", sequence=2**32),
        lambda: CoinbaseInput(b"\x01\x00", sequence=-1),
        lambda: TxOut(2**63, b""),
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
