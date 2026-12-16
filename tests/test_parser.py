"""Tests for the transaction parser, against hand-built bytes and the live node.

Live checks compare every field with the node's own decoding (BTC_RPC_* env vars);
they never skip, so without a reachable node they fail.

Typical usage example:

    uv run pytest tests/test_parser.py
"""

from typing import Any

import anyio
import httpx
import pytest

from btc.script.script import ScriptWitness
from btc.tx.fetch import get_parsed_transaction, get_raw_transaction, input_values, prev_outputs
from btc.tx.parser import parse_transaction
from btc.tx.transaction import CoinbaseInput, TxIn
from btc.utils.encoding import encode_varint
from btc.utils.rpc import AsyncBitcoinRPC, RPCConfig

# --- hand-built transactions ---------------------------------------------------

PREV_TXID = bytes(range(32))


def _input(index: int = 0, script: bytes = b"\x51", sequence: int = 0xFFFFFFFD) -> bytes:
    return (
        PREV_TXID
        + index.to_bytes(4, "little")
        + encode_varint(len(script))
        + script
        + sequence.to_bytes(4, "little")
    )


def _coinbase_input(script: bytes = b"\x03\xa0\xbb\x0d") -> bytes:
    return bytes(32) + b"\xff" * 4 + encode_varint(len(script)) + script + b"\xff" * 4


def _output(value: int, script: bytes) -> bytes:
    return value.to_bytes(8, "little", signed=True) + encode_varint(len(script)) + script


def _witness(*items: bytes) -> bytes:
    return encode_varint(len(items)) + b"".join(encode_varint(len(i)) + i for i in items)


def build(
    inputs: list[bytes],
    outputs: list[bytes],
    witnesses: list[bytes] | None = None,
    *,
    version: int = 2,
    locktime: int = 0,
    flag: int = 0x01,
) -> str:
    """Serialize a transaction; with ``witnesses``, in the SegWit format."""
    segwit = witnesses is not None
    return (
        version.to_bytes(4, "little", signed=True)
        + (bytes([0x00, flag]) if segwit else b"")
        + encode_varint(len(inputs))
        + b"".join(inputs)
        + encode_varint(len(outputs))
        + b"".join(outputs)
        + (b"".join(witnesses) if segwit else b"")
        + locktime.to_bytes(4, "little")
    ).hex()


def test_legacy_transaction():
    raw = build(
        [_input(index=1, script=b"\x00\x01\x02", sequence=0xFFFFFFFE)],
        [_output(50_000, b"\x76\xa9"), _output(0, b"\x6a")],
        version=1,
        locktime=840_000,
    )
    tx = parse_transaction(raw)

    assert (tx.version, tx.locktime) == (1, 840_000)
    (tx_in,) = tx.inputs
    assert isinstance(tx_in, TxIn)
    assert tx_in.previous_output.txid == PREV_TXID
    assert tx_in.previous_output.index == 1
    assert tx_in.script_sig.raw == b"\x00\x01\x02"
    assert tx_in.sequence == 0xFFFFFFFE
    assert tx_in.witness == ScriptWitness()
    assert [(o.value, o.script_pubkey.raw) for o in tx.outputs] == [
        (50_000, b"\x76\xa9"),
        (0, b"\x6a"),
    ]
    assert not tx.has_witness


def test_signed_version():
    assert parse_transaction(build([_input()], [_output(1, b"")], version=-1)).version == -1


def test_segwit_witnesses_attach_to_their_inputs():
    sig, pubkey = b"\x30" * 71, b"\x02" * 33
    raw = build(
        [_input(index=0), _input(index=1), _input(index=2)],
        [_output(1_000, b"\x00\x14" + bytes(20))],
        [_witness(sig, pubkey), _witness(), _witness(b"")],  # 2 items, none, 1 empty item
    )
    tx = parse_transaction(raw)

    assert [i.previous_output.index for i in tx.inputs] == [0, 1, 2]
    assert [i.witness.stack for i in tx.inputs] == [(sig, pubkey), (), (b"",)]
    assert tx.has_witness


def test_segwit_coinbase_carries_witness_reserved_value():
    reserved = bytes(32)
    raw = build([_coinbase_input()], [_output(312_500_000, b"\x51")], [_witness(reserved)])
    tx = parse_transaction(raw)

    assert tx.is_coinbase
    (cb,) = tx.inputs
    assert isinstance(cb, CoinbaseInput)
    assert cb.coinbase == b"\x03\xa0\xbb\x0d"
    assert cb.witness == ScriptWitness((reserved,))


def test_serialized_legacy_round_trips():
    raw = build(
        [_input(index=1, script=b"\x00\x01\x02"), _input(index=2, script=bytes(300))],
        [_output(50_000, b"\x76\xa9"), _output(0, b"\x6a")],
        version=-1,
        locktime=840_000,
    )
    assert parse_transaction(raw).serialized_legacy().hex() == raw


def test_serialized_legacy_leaves_out_witnesses():
    inputs, outputs = [_input(), _input(index=1)], [_output(1_000, b"\x51")]
    segwit = parse_transaction(build(inputs, outputs, [_witness(b"\x30" * 71), _witness()]))
    assert segwit.serialized_legacy().hex() == build(inputs, outputs)


def test_serialized_legacy_coinbase():
    raw = build([_coinbase_input()], [_output(5_000_000_000, b"\xac")])
    assert parse_transaction(raw).serialized_legacy().hex() == raw


def test_serialized_segwit_round_trips():
    raw = build(
        [_input(), _input(index=1), _input(index=2)],
        [_output(1_000, b"\x51")],
        [_witness(b"\x30" * 71, b"\x02" * 33), _witness(), _witness(bytes(300))],
    )
    tx = parse_transaction(raw)
    assert tx.serialized_segwit().hex() == raw
    assert tx.serialized().hex() == raw


def test_serialized_picks_the_format_from_the_witnesses():
    legacy = parse_transaction(build([_input()], [_output(1, b"")]))
    assert legacy.serialized() == legacy.serialized_legacy()
    with pytest.raises(ValueError, match="no input has witness data"):
        legacy.serialized_segwit()


def test_legacy_coinbase():
    tx = parse_transaction(build([_coinbase_input()], [_output(5_000_000_000, b"\xac")]))
    assert tx.is_coinbase
    assert not tx.has_witness


def test_large_witness_item_uses_multibyte_varint():
    item = bytes(300)  # length 300 needs the 0xfd varint form
    tx = parse_transaction(build([_input()], [_output(1, b"")], [_witness(item)]))
    assert tx.inputs[0].witness == ScriptWitness((item,))


def test_unknown_segwit_flag_is_rejected():
    raw = build([_input()], [_output(1, b"")], [_witness(b"\x01")], flag=0x02)
    with pytest.raises(ValueError, match="Unknown transaction optional data"):
        parse_transaction(raw)


def test_segwit_format_with_only_empty_witnesses_is_rejected():
    raw = build([_input(), _input(index=1)], [_output(1, b"")], [_witness(), _witness()])
    with pytest.raises(ValueError, match="Superfluous witness record"):
        parse_transaction(raw)


def test_extra_bytes_are_rejected():
    raw = build([_input()], [_output(1, b"")]) + "00"
    with pytest.raises(ValueError, match="Extra bytes"):
        parse_transaction(raw)


@pytest.mark.parametrize("cut", [1, 4, 40])
def test_truncated_transaction_is_rejected(cut):
    raw = build([_input()], [_output(1, b"")], [_witness(b"\x01" * 8)])
    with pytest.raises(ValueError):
        parse_transaction(raw[: -2 * cut])


# --- live checks against the node ----------------------------------------------

BLOCKS = {
    170: "first bitcoin payment, legacy only",
    481_824: "SegWit activation: mostly legacy, first SegWit spends",
    709_632: "Taproot activation: mostly SegWit",
}
TXIDS = {
    "74cc75fc37a09c5d9958dd7a971fe54d6c35d5f597a1a34d059c66e60c7dfd2a": "5 SegWit inputs",
    "5ad5144995a44f3c4f3f6cbddc3a0e80e60a272350c82d46201705b702310364": "taproot key spend",
}


def _node_call(method: str, *params: Any) -> Any:
    cfg = RPCConfig.from_env()
    try:
        cfg.auth()
    except (OSError, ValueError) as e:
        pytest.fail(f"no RPC credentials: {e}")

    async def call() -> Any:
        async with AsyncBitcoinRPC(cfg) as rpc:
            return await rpc.call(method, *params)

    try:
        return anyio.run(call)
    except httpx.ConnectError as e:
        pytest.fail(f"node unreachable at {cfg.url}: {e}")


def assert_matches_node(ref: dict[str, Any]) -> None:
    """Parse ``ref["hex"]`` and check every field against the node's decoding ``ref``."""
    tx = parse_transaction(ref["hex"])
    where = ref["txid"]

    assert tx.version == ref["version"], where
    assert tx.locktime == ref["locktime"], where
    assert tx.has_witness == (ref["hash"] != ref["txid"]), where

    # Serializing must give back the node's exact bytes, legacy or SegWit; and the txid,
    # hashed from the legacy serialization, must match too.
    assert tx.serialized().hex() == ref["hex"], where
    assert tx.id() == ref["txid"], where
    assert tx.wtxid() == ref["hash"], where  # the node calls the wtxid "hash"
    assert tx.size() == ref["size"], where
    assert tx.weight() == ref["weight"], where
    assert tx.vsize() == ref["vsize"], where

    assert tx.tx_in_count == len(ref["vin"]), where
    for i, (tx_in, vin) in enumerate(zip(tx.inputs, ref["vin"], strict=True)):
        at = f"{where} vin[{i}]"
        assert tx_in.sequence == vin["sequence"], at
        assert [w.hex() for w in tx_in.witness] == vin.get("txinwitness", []), at
        if "coinbase" in vin:
            assert isinstance(tx_in, CoinbaseInput), at
            assert tx_in.coinbase.hex() == vin["coinbase"], at
        else:
            assert isinstance(tx_in, TxIn), at
            assert tx_in.previous_output.txid[::-1].hex() == vin["txid"], at
            assert tx_in.previous_output.index == vin["vout"], at
            assert tx_in.script_sig.raw.hex() == vin["scriptSig"]["hex"], at

    assert tx.tx_out_count == len(ref["vout"]), where
    for i, (tx_out, vout) in enumerate(zip(tx.outputs, ref["vout"], strict=True)):
        at = f"{where} vout[{i}]"
        assert tx_out.value == round(vout["value"] * 100_000_000), at  # BTC -> satoshis
        assert tx_out.script_pubkey.raw.hex() == vout["scriptPubKey"]["hex"], at


@pytest.mark.parametrize("height", list(BLOCKS), ids=[f"block-{h}" for h in BLOCKS])
def test_every_transaction_in_block_matches_node(height):
    block = _node_call("getblock", _node_call("getblockhash", height), 2)  # 2: with tx hex
    assert block["tx"][0]["vin"][0].get("coinbase"), "first transaction should be the coinbase"
    for ref in block["tx"]:
        assert_matches_node(ref)


@pytest.mark.parametrize("txid", list(TXIDS), ids=list(TXIDS.values()))
def test_transaction_matches_node(txid):
    assert_matches_node(_node_call("getrawtransaction", txid, 1))


# Fees: each input's value comes from the output it spends, fetched from the node.
FEE_SAMPLE = 10  # non-coinbase transactions per block: each needs its inputs looked up


def assert_fee_matches_node(ref: dict[str, Any]) -> None:
    tx = parse_transaction(ref["hex"])
    fee = tx.fee(anyio.run(input_values, tx))
    assert fee == round(ref["fee"] * 100_000_000), ref["txid"]  # BTC -> satoshis


@pytest.mark.parametrize("height", list(BLOCKS), ids=[f"block-{h}" for h in BLOCKS])
def test_fee_matches_node(height):
    block = _node_call("getblock", _node_call("getblockhash", height), 2)  # 2: with fees
    for ref in block["tx"][1 : FEE_SAMPLE + 1]:
        assert_fee_matches_node(ref)


@pytest.mark.parametrize("txid", list(TXIDS), ids=list(TXIDS.values()))
def test_transaction_fee_matches_node(txid):
    assert_fee_matches_node(_node_call("getrawtransaction", txid, 2))  # 2: with fee


def test_input_values_rejects_coinbase():
    block = _node_call("getblock", _node_call("getblockhash", 170), 2)
    coinbase = parse_transaction(block["tx"][0]["hex"])
    with pytest.raises(ValueError, match="coinbase"):
        anyio.run(input_values, coinbase)


@pytest.mark.parametrize("txid", list(TXIDS), ids=list(TXIDS.values()))
def test_prev_outputs_match_node(txid):
    ref = _node_call("getrawtransaction", txid, 2)  # 2: each input's prevout
    tx = parse_transaction(ref["hex"])
    outputs = anyio.run(prev_outputs, tx)
    assert [(o.value, o.script_pubkey.raw.hex()) for o in outputs] == [
        (round(vin["prevout"]["value"] * 100_000_000), vin["prevout"]["scriptPubKey"]["hex"])
        for vin in ref["vin"]
    ]


def test_parsed_transactions_are_cached_and_match_the_raw_bytes():
    txid = next(iter(TXIDS))
    first = anyio.run(get_parsed_transaction, txid)
    assert anyio.run(get_parsed_transaction, txid) is first  # second call: from the cache
    assert first == parse_transaction(anyio.run(get_raw_transaction, txid))
    assert first.id() == txid
