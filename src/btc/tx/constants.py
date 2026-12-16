"""Transaction constants: sighash types, sequence, SegWit markers, coinbase limits, weight."""

from typing import Final

__all__ = [
    "COINBASE_SCRIPT_MAX_SIZE",
    "COINBASE_SCRIPT_MIN_SIZE",
    "NULL_OUTPOINT_INDEX",
    "NULL_OUTPOINT_TXID",
    "SEGWIT_FLAG",
    "SEGWIT_MARKER",
    "SEQUENCE_FINAL",
    "SIGHASH_ALL",
    "SIGHASH_NONE",
    "SIGHASH_SINGLE",
    "WITNESS_SCALE_FACTOR",
]

SIGHASH_ALL: Final[int] = 1
SIGHASH_NONE: Final[int] = 2
SIGHASH_SINGLE: Final[int] = 3

SEQUENCE_FINAL: Final[int] = 0xFFFFFFFF

# SegWit serialization: after the version, a 0x00 marker (where a legacy transaction
# has its input count, which is never 0), then a flags byte. 0x01, witness data after
# the outputs, is the only flag defined.
SEGWIT_MARKER: Final[int] = 0x00
SEGWIT_FLAG: Final[int] = 0x01

# A coinbase input spends no earlier output: its outpoint is all zeros with index 0xffffffff.
NULL_OUTPOINT_TXID: Final[bytes] = bytes(32)
NULL_OUTPOINT_INDEX: Final[int] = 0xFFFFFFFF

# Consensus limits on the size of a coinbase input's script (the miner's data).
COINBASE_SCRIPT_MIN_SIZE: Final[int] = 2
COINBASE_SCRIPT_MAX_SIZE: Final[int] = 100

# BIP 141 weight: each non-witness byte counts 4 times, each witness byte once.
# A virtual byte (vbyte) is 4 weight units.
WITNESS_SCALE_FACTOR: Final[int] = 4
