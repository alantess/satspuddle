"""Encoding rules for signatures and public keys on the stack, as in Core's interpreter.cpp.

A script signature is a DER signature followed by a one-byte sighash type. How strictly
it must be encoded depends on the flags: DERSIG (BIP 66, consensus since block 363,725)
requires strict DER; LOW_S, STRICTENC and WITNESS_PUBKEYTYPE are relay policy. An empty
signature always passes: it is how a script fails a check on purpose.

Typical usage example:

    check_signature_encoding(sig, flags)  # raises ScriptError: SIG_DER, SIG_HIGH_S, ...
    check_pubkey_encoding(pubkey, flags, SigVersion.BASE)
"""

from typing import Final

from btc.ecc.constants import SEC_COMPRESSED_SIZE, SEC_UNCOMPRESSED_SIZE, N
from btc.ecc.signature import Signature
from btc.script.errors import ScriptError, ScriptErrorCode
from btc.script.flags import ScriptFlags, SigVersion
from btc.tx.constants import SIGHASH_ALL, SIGHASH_ANYONECANPAY, SIGHASH_SINGLE

__all__ = ["check_pubkey_encoding", "check_signature_encoding", "is_valid_signature_encoding"]

# Any of these makes a non-empty signature need strict DER.
_STRICT_DER_FLAGS: Final = ScriptFlags.DERSIG | ScriptFlags.LOW_S | ScriptFlags.STRICTENC


def is_valid_signature_encoding(sig: bytes) -> bool:
    """True if sig is strict DER plus a sighash byte: BIP 66's IsValidSignatureEncoding.

    The format is 0x30 <len> 0x02 <len R> <R> 0x02 <len S> <S> <sighash type>, where R
    and S are positive and carry no leading zero byte they don't need. Same rules as
    Signature.parse, kept byte-level to mirror Core: change both together.
    """
    if not 9 <= len(sig) <= 73:
        return False
    if sig[0] != 0x30 or sig[1] != len(sig) - 3:  # the length covers all but tag, length, type
        return False
    len_r = sig[3]
    if 5 + len_r >= len(sig):
        return False
    len_s = sig[5 + len_r]
    if len_r + len_s + 7 != len(sig):
        return False
    return _is_der_integer(sig, 2, len_r) and _is_der_integer(sig, 4 + len_r, len_s)


def _is_der_integer(sig: bytes, tag: int, length: int) -> bool:
    """True if the INTEGER at sig[tag] is tagged 0x02, not empty, positive and minimal."""
    if sig[tag] != 0x02 or length == 0:
        return False
    first = tag + 2
    if sig[first] & 0x80:
        return False  # negative
    return not (length > 1 and sig[first] == 0 and not sig[first + 1] & 0x80)


def _is_low_s(sig: bytes) -> bool:
    """True if S is at most N/2 (BIP 146), parsed leniently like Core's CheckLowS."""
    # (r, s) and (r, N - s) both verify, so allowing only the low S stops anyone from
    # flipping it to change the txid. An S >= N parses as zero: it passes here and fails
    # verification instead.
    return Signature.parse_lax(sig[:-1]).s <= N // 2


def _is_defined_hash_type(sig: bytes) -> bool:
    base_type = sig[-1] & ~SIGHASH_ANYONECANPAY
    return SIGHASH_ALL <= base_type <= SIGHASH_SINGLE


def check_signature_encoding(sig: bytes, flags: ScriptFlags) -> None:
    """Raise ScriptError if sig breaks an encoding rule the flags enable."""
    if not sig:
        return
    if flags & _STRICT_DER_FLAGS and not is_valid_signature_encoding(sig):
        raise ScriptError(ScriptErrorCode.SIG_DER, f"{len(sig)}-byte signature isn't strict DER")
    if ScriptFlags.LOW_S in flags and not _is_low_s(sig):
        raise ScriptError(ScriptErrorCode.SIG_HIGH_S)
    if ScriptFlags.STRICTENC in flags and not _is_defined_hash_type(sig):
        raise ScriptError(ScriptErrorCode.SIG_HASHTYPE, f"sighash type {sig[-1]:#04x}")


def _is_compressed(pubkey: bytes) -> bool:
    return len(pubkey) == SEC_COMPRESSED_SIZE and pubkey[0] in (0x02, 0x03)


def check_pubkey_encoding(pubkey: bytes, flags: ScriptFlags, sig_version: SigVersion) -> None:
    """Raise ScriptError if pubkey breaks an encoding rule the flags enable.

    Args:
        pubkey: The SEC-encoded key from the stack.
        flags: The rules being enforced.
        sig_version: SegWit v0 scripts may need compressed keys (WITNESS_PUBKEYTYPE).
    """
    if ScriptFlags.STRICTENC in flags and not (
        _is_compressed(pubkey) or (len(pubkey) == SEC_UNCOMPRESSED_SIZE and pubkey[0] == 0x04)
    ):
        raise ScriptError(ScriptErrorCode.PUBKEYTYPE, f"{len(pubkey)}-byte key")
    if (
        ScriptFlags.WITNESS_PUBKEYTYPE in flags
        and sig_version is SigVersion.WITNESS_V0
        and not _is_compressed(pubkey)
    ):
        raise ScriptError(ScriptErrorCode.WITNESS_PUBKEYTYPE, f"{len(pubkey)}-byte key")
