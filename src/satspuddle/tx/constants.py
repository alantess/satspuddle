"""Transaction constants: final sequence, SegWit markers, coinbase limits, weight."""

from typing import Final

from satspuddle.utils.constants import HASH_SIZE

__all__ = [
    "COINBASE_SCRIPT_MAX_SIZE",
    "COINBASE_SCRIPT_MIN_SIZE",
    "NULL_OUTPOINT_INDEX",
    "NULL_OUTPOINT_TXID",
    "SEGWIT_FLAG",
    "SEGWIT_MARKER",
    "SEQUENCE_FINAL",
    "WITNESS_SCALE_FACTOR",
]

SEQUENCE_FINAL: Final[int] = 0xFFFFFFFF

# SegWit serialization: after the version, a 0x00 marker (where a legacy transaction
# has its input count, which is never 0), then a flags byte. 0x01, witness data after
# the outputs, is the only flag defined.
SEGWIT_MARKER: Final[int] = 0x00
SEGWIT_FLAG: Final[int] = 0x01

# A coinbase input spends no earlier output: its outpoint is all zeros with index 0xffffffff.
NULL_OUTPOINT_TXID: Final[bytes] = bytes(HASH_SIZE)
NULL_OUTPOINT_INDEX: Final[int] = 0xFFFFFFFF

# Consensus limits on the size of a coinbase input's script (the miner's data).
COINBASE_SCRIPT_MIN_SIZE: Final[int] = 2
COINBASE_SCRIPT_MAX_SIZE: Final[int] = 100

# BIP 141 weight: each non-witness byte counts 4 times, each witness byte once.
# A virtual byte (vbyte) is 4 weight units.
WITNESS_SCALE_FACTOR: Final[int] = 4
