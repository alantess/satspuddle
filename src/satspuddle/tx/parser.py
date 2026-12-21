"""Parse raw transaction hex into Transaction objects, legacy or SegWit (BIP 144).

Rejects what Bitcoin Core rejects: unknown SegWit flags, the SegWit format with every
witness empty, truncated data and trailing bytes.

Typical usage example:

    tx = parse_transaction(raw_hex)
    tx.id()
"""

from dataclasses import replace
from io import SEEK_CUR, BytesIO
from typing import BinaryIO

from satspuddle.script.script import Script, ScriptWitness
from satspuddle.tx.constants import SEGWIT_FLAG, SEGWIT_MARKER
from satspuddle.tx.transaction import CoinbaseInput, Outpoint, Transaction, TxIn, TxOut
from satspuddle.utils.constants import HASH_SIZE
from satspuddle.utils.encoding import little_endian_to_int, read_varint
from satspuddle.utils.helpers import read_exact
from satspuddle.utils.log import get_logger, log_error

log = get_logger("tx_parser")


def parse_input(stream: BinaryIO) -> TxIn | CoinbaseInput:
    txid = read_exact(stream, HASH_SIZE, "outpoint txid")
    outpoint = Outpoint(txid, little_endian_to_int(read_exact(stream, 4, "outpoint index")))
    if outpoint.is_null:
        coinbase = read_exact(stream, read_varint(stream), "coinbase script")
        return CoinbaseInput(coinbase, little_endian_to_int(read_exact(stream, 4, "sequence")))
    script_sig = Script.parse(stream)
    return TxIn(outpoint, script_sig, little_endian_to_int(read_exact(stream, 4, "sequence")))


def parse_output(stream: BinaryIO) -> TxOut:
    value = little_endian_to_int(read_exact(stream, 8, "output value"), signed=True)
    return TxOut(value, Script.parse(stream))


def read_transaction(stream: BinaryIO) -> Transaction:
    version = little_endian_to_int(read_exact(stream, 4, "version"), signed=True)
    segwit = read_exact(stream, 1, "input count")[0] == SEGWIT_MARKER
    if segwit:
        flags = read_exact(stream, 1, "SegWit flag")[0]
        if flags != SEGWIT_FLAG:
            raise log_error(
                log, ValueError(f"Unknown transaction optional data: flags {flags:#04x}")
            )
    else:
        stream.seek(-1, SEEK_CUR)  # no marker: that byte was the input count

    inputs = tuple(parse_input(stream) for _ in range(read_varint(stream)))
    outputs = tuple(parse_output(stream) for _ in range(read_varint(stream)))

    if segwit:
        # One witness per input, in input order, after all the outputs.
        inputs = tuple(replace(tx_in, witness=ScriptWitness.parse(stream)) for tx_in in inputs)

    locktime = little_endian_to_int(read_exact(stream, 4, "locktime"))
    tx = Transaction(version, inputs, outputs, locktime)
    if segwit and not tx.has_witness:
        raise log_error(log, ValueError("Superfluous witness record: every witness is empty"))
    return tx


def parse_transaction(raw_hex: str) -> Transaction:
    stream = BytesIO(bytes.fromhex(raw_hex))
    tx = read_transaction(stream)
    if stream.read(1):  # inside a block the next tx follows, so only a lone tx checks this
        raise log_error(log, ValueError("Extra bytes after transaction"))
    return tx
