"""Transaction constants: sighash types, sequence fields, SegWit markers, coinbase limits, weight."""

from typing import Final

from btc.utils.constants import HASH_SIZE

__all__ = [
    "COINBASE_SCRIPT_MAX_SIZE",
    "COINBASE_SCRIPT_MIN_SIZE",
    "NULL_OUTPOINT_INDEX",
    "NULL_OUTPOINT_TXID",
    "SEGWIT_FLAG",
    "SEGWIT_MARKER",
    "SEQUENCE_FINAL",
    "SEQUENCE_LOCKTIME_DISABLE_FLAG",
    "SEQUENCE_LOCKTIME_MASK",
    "SEQUENCE_LOCKTIME_TYPE_FLAG",
    "SIGHASH_ALL",
    "SIGHASH_ANYONECANPAY",
    "SIGHASH_NONE",
    "SIGHASH_SINGLE",
    "WITNESS_SCALE_FACTOR",
]

# A signature's last byte says what it signs: all outputs, none, or the one at its own index.
SIGHASH_ALL: Final[int] = 1
SIGHASH_NONE: Final[int] = 2
SIGHASH_SINGLE: Final[int] = 3
# Combined with one of the above: sign only this input, so others can add inputs.
SIGHASH_ANYONECANPAY: Final[int] = 0x80

SEQUENCE_FINAL: Final[int] = 0xFFFFFFFF

# BIP 68 relative lock times, read from an input's sequence (transaction version 2+).
SEQUENCE_LOCKTIME_DISABLE_FLAG: Final[int] = 1 << 31  # set: no relative lock time
SEQUENCE_LOCKTIME_TYPE_FLAG: Final[int] = 1 << 22  # set: units of 512 seconds, else blocks
SEQUENCE_LOCKTIME_MASK: Final[int] = 0x0000FFFF  # the lock time itself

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
