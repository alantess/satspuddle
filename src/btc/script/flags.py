"""Script verification flags and signature versions, as in Bitcoin Core's interpreter.h.

Flags switch on rules beyond the original ones. Soft forks made some of them consensus
from their activation height (P2SH, DERSIG, CHECKLOCKTIMEVERIFY, WITNESS, TAPROOT, ...);
the rest are relay policy only. The bit values match Core's, so they can be compared.
``MANDATORY_FLAGS`` is every soft fork (consensus at today's tip); ``STANDARD_FLAGS``
adds the policy rules a node checks before relaying a transaction.

Typical usage example:

    flags = ScriptFlags.P2SH | ScriptFlags.MINIMALDATA
    if ScriptFlags.MINIMALDATA in flags:
        ...
    verify_script(script_sig, script_pubkey, witness, STANDARD_FLAGS, checker)
"""

from enum import IntEnum, IntFlag
from typing import Final

__all__ = ["MANDATORY_FLAGS", "STANDARD_FLAGS", "ScriptFlags", "SigVersion"]


class ScriptFlags(IntFlag):
    """Optional script rules to enforce, like Core's SCRIPT_VERIFY_* flags."""

    NONE = 0
    P2SH = 1 << 0  # BIP 16: run the redeem script of P2SH outputs
    STRICTENC = 1 << 1  # signatures and pubkeys must be strictly encoded
    DERSIG = 1 << 2  # BIP 66: strict DER signatures
    LOW_S = 1 << 3  # signatures must use the low S value
    NULLDUMMY = 1 << 4  # BIP 147: CHECKMULTISIG's extra pop must be empty
    SIGPUSHONLY = 1 << 5  # script_sig may only push
    MINIMALDATA = 1 << 6  # pushes and numbers must use their shortest encoding
    DISCOURAGE_UPGRADABLE_NOPS = 1 << 7  # fail on NOP1, NOP4-NOP10 (reserved for soft forks)
    CLEANSTACK = 1 << 8  # exactly one item left on the stack
    CHECKLOCKTIMEVERIFY = 1 << 9  # BIP 65
    CHECKSEQUENCEVERIFY = 1 << 10  # BIP 112
    WITNESS = 1 << 11  # BIP 141: SegWit
    DISCOURAGE_UPGRADABLE_WITNESS_PROGRAM = 1 << 12
    MINIMALIF = 1 << 13  # SegWit v0 IF/NOTIF input must be empty or 0x01
    NULLFAIL = 1 << 14  # a failed signature check must have an empty signature
    WITNESS_PUBKEYTYPE = 1 << 15  # SegWit v0 pubkeys must be compressed
    CONST_SCRIPTCODE = 1 << 16  # no OP_CODESEPARATOR or FindAndDelete match in legacy scripts
    TAPROOT = 1 << 17  # BIP 341/342
    DISCOURAGE_UPGRADABLE_TAPROOT_VERSION = 1 << 18
    DISCOURAGE_OP_SUCCESS = 1 << 19
    DISCOURAGE_UPGRADABLE_PUBKEYTYPE = 1 << 20


# Core's MANDATORY_SCRIPT_VERIFY_FLAGS: all the soft forks, so consensus for a new transaction.
MANDATORY_FLAGS: Final = (
    ScriptFlags.P2SH
    | ScriptFlags.DERSIG
    | ScriptFlags.NULLDUMMY
    | ScriptFlags.CHECKLOCKTIMEVERIFY
    | ScriptFlags.CHECKSEQUENCEVERIFY
    | ScriptFlags.WITNESS
    | ScriptFlags.TAPROOT
)

# Core's STANDARD_SCRIPT_VERIFY_FLAGS: what a node checks before relaying or mining a transaction.
STANDARD_FLAGS: Final = (
    MANDATORY_FLAGS
    | ScriptFlags.STRICTENC
    | ScriptFlags.MINIMALDATA
    | ScriptFlags.DISCOURAGE_UPGRADABLE_NOPS
    | ScriptFlags.CLEANSTACK
    | ScriptFlags.MINIMALIF
    | ScriptFlags.NULLFAIL
    | ScriptFlags.LOW_S
    | ScriptFlags.DISCOURAGE_UPGRADABLE_WITNESS_PROGRAM
    | ScriptFlags.WITNESS_PUBKEYTYPE
    | ScriptFlags.CONST_SCRIPTCODE
    | ScriptFlags.DISCOURAGE_UPGRADABLE_TAPROOT_VERSION
    | ScriptFlags.DISCOURAGE_OP_SUCCESS
    | ScriptFlags.DISCOURAGE_UPGRADABLE_PUBKEYTYPE
)


class SigVersion(IntEnum):
    """Which rules a script runs under: legacy, SegWit v0, or Taproot."""

    BASE = 0  # script_sig, script_pubkey and P2SH redeem scripts
    WITNESS_V0 = 1  # P2WPKH and P2WSH (BIP 141/143)
    TAPROOT = 2  # key path spends (BIP 341): no script runs
    TAPSCRIPT = 3  # script path spends (BIP 342)
