"""Scripts, script numbers and script errors, as in Bitcoin Core (src/script/script.h)."""

from dataclasses import dataclass

__all__ = ["Script", "ScriptError", "ScriptNum"]


class ScriptError(Exception):
    """A script failed: malformed, over a limit, or evaluated to false."""


@dataclass(frozen=True, slots=True)
class Script:
    """A script, such as an input's script_sig or an output's script_pubkey.

    Holds the script's exact bytes, like Core's ``CScript``: re-encoding parsed opcodes
    could produce different bytes (e.g. a push written in a non-minimal form), which
    would change the transaction's txid.
    """

    raw: bytes = b""


@dataclass(frozen=True, slots=True)
class ScriptNum:
    """A number on the script stack, like Core's ``CScriptNum``.

    Serialized little-endian with a sign bit; operands read from the stack are limited
    to 4 bytes, but results of arithmetic can be larger.
    """

    value: int = 0
