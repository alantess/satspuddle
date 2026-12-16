"""Script limits, opcodes and ScriptNum encoding constants, as in Bitcoin Core's script.h."""

from enum import IntEnum
from typing import Final

__all__ = [
    "ANNEX_TAG",
    "DEFAULT_MAX_BYTES",
    "LOCKTIME_MAX",
    "LOCKTIME_THRESHOLD",
    "MAGNITUDE_MASK",
    "MAX_OPCODE",
    "MAX_OPS_PER_SCRIPT",
    "MAX_PUBKEYS_PER_MULTISIG",
    "MAX_PUBKEYS_PER_MULTI_A",
    "MAX_SCRIPT_ELEMENT_SIZE",
    "MAX_SCRIPT_SIZE",
    "MAX_STACK_SIZE",
    "SIGN_BIT",
    "VALIDATION_WEIGHT_OFFSET",
    "VALIDATION_WEIGHT_PER_SIGOP_PASSED",
    "OpCode",
]

# --- limits --------------------------------------------------------------------

# Maximum number of bytes pushable to the stack.
MAX_SCRIPT_ELEMENT_SIZE: Final[int] = 520

# Maximum number of non-push operations per script.
MAX_OPS_PER_SCRIPT: Final[int] = 201

# Maximum number of public keys per multisig.
MAX_PUBKEYS_PER_MULTISIG: Final[int] = 20

# Maximum number of keys in OP_CHECKSIGADD-based scripts, due to the BIP 342 stack limit.
MAX_PUBKEYS_PER_MULTI_A: Final[int] = 999

# Maximum script length in bytes.
MAX_SCRIPT_SIZE: Final[int] = 10_000

# Maximum number of values on the script interpreter stack.
MAX_STACK_SIZE: Final[int] = 1000

# nLockTime below this is a block height, otherwise a Unix timestamp
# (Tue Nov 5 00:53:20 1985 UTC).
LOCKTIME_THRESHOLD: Final[int] = 500_000_000

# Maximum nLockTime. A lock time is the last invalid timestamp, so a transaction with
# this one is never valid, unless lock time checking is disabled by setting every
# input's sequence to SEQUENCE_FINAL.
LOCKTIME_MAX: Final[int] = 0xFFFFFFFF

# With at least two witness elements on an input, a last element whose first byte is
# 0x50 is the annex: data with a meaning independent of the script.
ANNEX_TAG: Final[int] = 0x50

# Validation weight per passing signature (Tapscript only, BIP 342).
VALIDATION_WEIGHT_PER_SIGOP_PASSED: Final[int] = 50

# Weight budget added to the witness size (Tapscript only, BIP 342).
VALIDATION_WEIGHT_OFFSET: Final[int] = 50


# --- opcodes -------------------------------------------------------------------


class OpCode(IntEnum):
    """A script opcode: an int, so it compares and serializes as its byte.

    Bytes 0x01-0x4b are not opcodes but direct pushes of that many bytes. Aliases share
    a value with the opcode above them, so ``OpCode(0x00)`` is ``OP_0``, not ``OP_FALSE``.
    """

    # push value
    OP_0 = 0x00
    OP_FALSE = OP_0
    OP_PUSHDATA1 = 0x4C
    OP_PUSHDATA2 = 0x4D
    OP_PUSHDATA4 = 0x4E
    OP_1NEGATE = 0x4F
    OP_RESERVED = 0x50
    OP_1 = 0x51
    OP_TRUE = OP_1
    OP_2 = 0x52
    OP_3 = 0x53
    OP_4 = 0x54
    OP_5 = 0x55
    OP_6 = 0x56
    OP_7 = 0x57
    OP_8 = 0x58
    OP_9 = 0x59
    OP_10 = 0x5A
    OP_11 = 0x5B
    OP_12 = 0x5C
    OP_13 = 0x5D
    OP_14 = 0x5E
    OP_15 = 0x5F
    OP_16 = 0x60

    # control
    OP_NOP = 0x61
    OP_VER = 0x62
    OP_IF = 0x63
    OP_NOTIF = 0x64
    OP_VERIF = 0x65
    OP_VERNOTIF = 0x66
    OP_ELSE = 0x67
    OP_ENDIF = 0x68
    OP_VERIFY = 0x69
    OP_RETURN = 0x6A

    # stack ops
    OP_TOALTSTACK = 0x6B
    OP_FROMALTSTACK = 0x6C
    OP_2DROP = 0x6D
    OP_2DUP = 0x6E
    OP_3DUP = 0x6F
    OP_2OVER = 0x70
    OP_2ROT = 0x71
    OP_2SWAP = 0x72
    OP_IFDUP = 0x73
    OP_DEPTH = 0x74
    OP_DROP = 0x75
    OP_DUP = 0x76
    OP_NIP = 0x77
    OP_OVER = 0x78
    OP_PICK = 0x79
    OP_ROLL = 0x7A
    OP_ROT = 0x7B
    OP_SWAP = 0x7C
    OP_TUCK = 0x7D

    # splice ops
    OP_CAT = 0x7E
    OP_SUBSTR = 0x7F
    OP_LEFT = 0x80
    OP_RIGHT = 0x81
    OP_SIZE = 0x82

    # bit logic
    OP_INVERT = 0x83
    OP_AND = 0x84
    OP_OR = 0x85
    OP_XOR = 0x86
    OP_EQUAL = 0x87
    OP_EQUALVERIFY = 0x88
    OP_RESERVED1 = 0x89
    OP_RESERVED2 = 0x8A

    # numeric
    OP_1ADD = 0x8B
    OP_1SUB = 0x8C
    OP_2MUL = 0x8D
    OP_2DIV = 0x8E
    OP_NEGATE = 0x8F
    OP_ABS = 0x90
    OP_NOT = 0x91
    OP_0NOTEQUAL = 0x92

    OP_ADD = 0x93
    OP_SUB = 0x94
    OP_MUL = 0x95
    OP_DIV = 0x96
    OP_MOD = 0x97
    OP_LSHIFT = 0x98
    OP_RSHIFT = 0x99

    OP_BOOLAND = 0x9A
    OP_BOOLOR = 0x9B
    OP_NUMEQUAL = 0x9C
    OP_NUMEQUALVERIFY = 0x9D
    OP_NUMNOTEQUAL = 0x9E
    OP_LESSTHAN = 0x9F
    OP_GREATERTHAN = 0xA0
    OP_LESSTHANOREQUAL = 0xA1
    OP_GREATERTHANOREQUAL = 0xA2
    OP_MIN = 0xA3
    OP_MAX = 0xA4

    OP_WITHIN = 0xA5

    # crypto
    OP_RIPEMD160 = 0xA6
    OP_SHA1 = 0xA7
    OP_SHA256 = 0xA8
    OP_HASH160 = 0xA9
    OP_HASH256 = 0xAA
    OP_CODESEPARATOR = 0xAB
    OP_CHECKSIG = 0xAC
    OP_CHECKSIGVERIFY = 0xAD
    OP_CHECKMULTISIG = 0xAE
    OP_CHECKMULTISIGVERIFY = 0xAF

    # expansion
    OP_NOP1 = 0xB0
    OP_CHECKLOCKTIMEVERIFY = 0xB1
    OP_NOP2 = OP_CHECKLOCKTIMEVERIFY
    OP_CHECKSEQUENCEVERIFY = 0xB2
    OP_NOP3 = OP_CHECKSEQUENCEVERIFY
    OP_NOP4 = 0xB3
    OP_NOP5 = 0xB4
    OP_NOP6 = 0xB5
    OP_NOP7 = 0xB6
    OP_NOP8 = 0xB7
    OP_NOP9 = 0xB8
    OP_NOP10 = 0xB9

    # Opcode added by BIP 342 (Tapscript)
    OP_CHECKSIGADD = 0xBA

    OP_INVALIDOPCODE = 0xFF


# Highest opcode outside Tapscript: OP_CHECKSIGADD (0xba), added by BIP 342, is above it.
MAX_OPCODE: Final[int] = OpCode.OP_NOP10

# --- script numbers ------------------------------------------------------------

# A script number's last byte holds the sign in its top bit, the magnitude in the rest.
SIGN_BIT: Final[int] = 0x80
MAGNITUDE_MASK: Final[int] = 0x7F

# Longest number arithmetic opcodes accept as input (Core's nDefaultMaxNumSize).
# OP_CHECKLOCKTIMEVERIFY and OP_CHECKSEQUENCEVERIFY allow 5.
DEFAULT_MAX_BYTES: Final[int] = 4
