"""Signature hashes: what a signature on one input actually signs.

``legacy_sighash`` is the original algorithm, Core's SignatureHash for SigVersion::BASE:
the double SHA-256 of a modified copy of the transaction. The sighash type, a
signature's last byte, picks what goes into that copy:

    ALL           every input and every output
    NONE          every input, no output: whoever relays it can redirect the coins
    SINGLE        every input, and the output at the signed input's index
    ANYONECANPAY  added to one of the above: only this input, so others can add theirs

Not yet: the BIP 143 (SegWit v0) and BIP 341 (Taproot) signature hashes.

Typical usage example:

    digest = legacy_sighash(tx, 0, prev_output.script_pubkey, SIGHASH_ALL)
    pubkey.verify(int.from_bytes(digest, "big"), signature)
"""

from typing import TYPE_CHECKING, Final

from btc.hash.hashes import double_sha256
from btc.script.constants import OpCode
from btc.script.script import Script
from btc.tx.constants import SIGHASH_ANYONECANPAY, SIGHASH_NONE, SIGHASH_SINGLE
from btc.utils.constants import HASH_SIZE
from btc.utils.encoding import encode_varint, int_to_little_endian
from btc.utils.log import get_logger, log_error

if TYPE_CHECKING:
    from btc.tx.transaction import Transaction

__all__ = ["legacy_sighash"]

log = get_logger("sighash")

_BASE_TYPE_MASK: Final = 0x1F
_CODESEPARATOR: Final = Script(bytes([OpCode.OP_CODESEPARATOR]))

# SIGHASH_SINGLE on an input with no output at its index signs this constant instead of
# the transaction: Core's uint256::ONE, 1 in internal (little-endian) byte order. Such a
# signature is valid in any transaction spending that input: a known, kept bug.
_SINGLE_BUG_HASH: Final = int_to_little_endian(1, HASH_SIZE)

# What SIGHASH_SINGLE signs for the outputs before the input's own: value -1, no script.
_BLANK_OUTPUT: Final = int_to_little_endian(-1, 8, signed=True) + encode_varint(0)


def legacy_sighash(tx: Transaction, index: int, script_code: Script, hash_type: int) -> bytes:
    """Hash what a legacy signature on tx.inputs[index] signs, in internal byte order.

    Args:
        tx: The spending transaction.
        index: The input being signed.
        script_code: The script being run, from its last executed OP_CODESEPARATOR and
            with the signature cut out (for P2PKH, simply the script_pubkey).
        hash_type: The sighash type, the signature's last byte (test vectors use any int32).
    """
    if not 0 <= index < len(tx.inputs):
        raise log_error(log, IndexError(f"input {index} of a {len(tx.inputs)}-input transaction"))
    base_type = hash_type & _BASE_TYPE_MASK
    if base_type == SIGHASH_SINGLE and index >= len(tx.outputs):
        return _SINGLE_BUG_HASH

    parts = [int_to_little_endian(tx.version, 4, signed=True)]

    # Inputs: only this one under ANYONECANPAY. Other inputs are signed without their
    # script (it will hold their own signatures) and, under NONE and SINGLE, without
    # their sequence, so their owners can still update it.
    signed = [index] if hash_type & SIGHASH_ANYONECANPAY else range(len(tx.inputs))
    blank_sequence = base_type in (SIGHASH_NONE, SIGHASH_SINGLE)
    parts.append(encode_varint(len(signed)))
    for i in signed:
        tx_in = tx.inputs[i]
        parts.append(tx_in.previous_output.serialize())
        if i == index:
            parts += (_serialize_script_code(script_code), int_to_little_endian(tx_in.sequence, 4))
        else:
            sequence = 0 if blank_sequence else tx_in.sequence
            parts += (encode_varint(0), int_to_little_endian(sequence, 4))

    # Outputs: none under NONE; under SINGLE, up to this input's index with all but that
    # one blanked; otherwise all of them.
    if base_type == SIGHASH_NONE:
        parts.append(encode_varint(0))
    elif base_type == SIGHASH_SINGLE:
        parts.append(encode_varint(index + 1))
        parts += [_BLANK_OUTPUT] * index
        parts.append(tx.outputs[index].serialize())
    else:
        parts.append(encode_varint(len(tx.outputs)))
        parts += (tx_out.serialize() for tx_out in tx.outputs)

    parts.append(int_to_little_endian(tx.locktime, 4))
    parts.append(int_to_little_endian(hash_type, 4, signed=True))  # 4 bytes, 1 in the signature
    return double_sha256(b"".join(parts))


def _serialize_script_code(script_code: Script) -> bytes:
    """Serialize script_code without its OP_CODESEPARATORs, as Core's SerializeScriptCode."""
    stripped, _ = script_code.find_and_delete(_CODESEPARATOR)
    return stripped.serialize()
