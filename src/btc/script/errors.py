"""Why a script failed to parse: Core's ScriptError_t codes (script_error.h) that apply.

Names and numbers match Core's ``SCRIPT_ERR_*`` values.

Typical usage example:

    try:
        ops = list(script.ops())
    except ScriptError as e:
        if e.code is ScriptErrorCode.BAD_OPCODE:
            ...
"""

from enum import IntEnum

__all__ = ["ScriptError", "ScriptErrorCode"]


class ScriptErrorCode(IntEnum):
    """A script failure reason, like Core's ScriptError_t."""

    SCRIPTNUM = 4  # a number overflowed or is non-minimally encoded
    BAD_OPCODE = 16  # an opcode is missing or not understood, e.g. a truncated push


class ScriptError(Exception):
    """A script failed to parse; the message is ``"<code name>: <detail>"``.

    Attributes:
        code: Why it failed.
    """

    def __init__(self, code: ScriptErrorCode, detail: str) -> None:
        super().__init__(f"{code.name}: {detail}")
        self.code = code
