"""Parse raw transaction hex into Transaction objects, legacy or SegWit (BIP 144).

Rejects what Bitcoin Core rejects: unknown SegWit flags, the SegWit format with every
witness empty, truncated data and trailing bytes.

Typical usage example:

    tx = parse_transaction(raw_hex)
    tx.id()
"""

from dataclasses import replace
from io import BytesIO
from typing import BinaryIO

from btc.script.script import Script, ScriptWitness
from btc.tx.constants import SEGWIT_FLAG, SEGWIT_MARKER
from btc.tx.transaction import CoinbaseInput, Outpoint, Transaction, TxIn, TxOut
from btc.utils.encoding import little_endian_to_int, read_varint
from btc.utils.log import get_logger, log_error

log = get_logger("tx_parser")


def read(stream: BinaryIO, n: int) -> bytes:
    """Read exactly n bytes, raising ValueError if the stream ends first."""
    data = stream.read(n)
    if len(data) != n:
        raise log_error(log, ValueError(f"Expected {n} bytes, but got {len(data)}."))
    return data


def parse_input(stream: BinaryIO) -> TxIn | CoinbaseInput:
    outpoint = Outpoint(txid=read(stream, 32), index=little_endian_to_int(read(stream, 4)))
    if outpoint.is_null:
        coinbase = read(stream, read_varint(stream))
        return CoinbaseInput(coinbase, little_endian_to_int(read(stream, 4)))
    script_sig = Script.parse(stream)
    return TxIn(outpoint, script_sig, little_endian_to_int(read(stream, 4)))


def parse_output(stream: BinaryIO) -> TxOut:
    value = int.from_bytes((read(stream, 8)), "little", signed=True)
    return TxOut(value, Script.parse(stream))


def parse_transaction(raw_hex: str) -> Transaction:
    stream = BytesIO(bytes.fromhex(raw_hex))
    version = int.from_bytes(read(stream, 4), "little", signed=True)
    segwit = stream.read(1) == bytes([SEGWIT_MARKER])
    if segwit:
        flags = read(stream, 1)[0]
        if flags != SEGWIT_FLAG:
            raise log_error(
                log, ValueError(f"Unknown transaction optional data: flags {flags:#04x}")
            )
    else:
        stream.seek(4)  # no marker: that byte was the input count

    inputs = tuple(parse_input(stream) for _ in range(read_varint(stream)))
    outputs = tuple(parse_output(stream) for _ in range(read_varint(stream)))

    if segwit:
        # One witness per input, in input order, after all the outputs.
        inputs = tuple(replace(tx_in, witness=ScriptWitness.parse(stream)) for tx_in in inputs)

    locktime = little_endian_to_int(read(stream, 4))
    if stream.read(1):
        raise log_error(log, ValueError("Extra bytes after transaction"))

    tx = Transaction(version, inputs, outputs, locktime)
    if segwit and not tx.has_witness:
        raise log_error(log, ValueError("Superfluous witness record: every witness is empty"))
    return tx
