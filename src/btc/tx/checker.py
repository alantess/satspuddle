"""Signature and lock time checks for one input of a real transaction.

``TransactionSignatureChecker`` is the interpreter's view of the transaction spending an
output, like Core's GenericTransactionSignatureChecker. It computes the signature hash
and verifies ECDSA signatures the way Core does (lenient DER, any S, hybrid keys), and
compares lock time operands with the transaction's lock time (BIP 65) and the input's
sequence (BIP 68/112).

Typical usage example:

    checker = TransactionSignatureChecker(tx, index=0, amount=prev_output.value)
    verify_script(tx.inputs[0].script_sig, prev_output.script_pubkey, witness, flags, checker)
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from btc.ecc.ecdsa import parse_public_key, verify
from btc.ecc.signature import Signature
from btc.script.checker import SignatureChecker
from btc.script.constants import LOCKTIME_THRESHOLD
from btc.script.flags import SigVersion
from btc.script.script import Script
from btc.tx.constants import (
    SEQUENCE_FINAL,
    SEQUENCE_LOCKTIME_DISABLE_FLAG,
    SEQUENCE_LOCKTIME_MASK,
    SEQUENCE_LOCKTIME_TYPE_FLAG,
)
from btc.tx.sighash import legacy_sighash
from btc.utils.constants import UINT32_MAX

if TYPE_CHECKING:
    from btc.tx.transaction import Transaction

__all__ = ["TransactionSignatureChecker"]

# The sequence bits BIP 68 gives a meaning: the unit flag and the lock time itself.
_SEQUENCE_LOCK_BITS: Final = SEQUENCE_LOCKTIME_TYPE_FLAG | SEQUENCE_LOCKTIME_MASK


@dataclass(frozen=True, slots=True)
class TransactionSignatureChecker(SignatureChecker):
    """Answers the interpreter's checks for input index of tx.

    Attributes:
        tx: The spending transaction.
        index: Which of its inputs is being verified.
        amount: The value of the output that input spends; SegWit signatures sign it.
    """

    tx: Transaction
    index: int
    amount: int

    def check_ecdsa_signature(
        self, sig: bytes, pubkey: bytes, script_code: Script, sig_version: SigVersion
    ) -> bool:
        if sig_version is not SigVersion.BASE:
            raise NotImplementedError("SegWit v0 signature hashes (BIP 143)")
        key = parse_public_key(pubkey)
        if key is None or not sig:
            return False
        try:
            signature = Signature.parse_lax(sig[:-1])  # the last byte is the sighash type
        except ValueError:
            return False
        digest = legacy_sighash(self.tx, self.index, script_code, sig[-1])
        return verify(key, digest, signature)

    def check_lock_time(self, lock_time: int) -> bool:
        tx_lock_time = self.tx.locktime
        # A height can't be compared with a time: both must be on the same side.
        if (lock_time < LOCKTIME_THRESHOLD) != (tx_lock_time < LOCKTIME_THRESHOLD):
            return False
        if lock_time > tx_lock_time:
            return False
        # A final sequence turns the transaction's lock time off, so it would skip this check.
        return self.tx.inputs[self.index].sequence != SEQUENCE_FINAL

    def check_sequence(self, sequence: int) -> bool:
        tx_sequence = self.tx.inputs[self.index].sequence
        if self.tx.version & UINT32_MAX < 2:  # BIP 68 starts at version 2, compared unsigned
            return False
        if tx_sequence & SEQUENCE_LOCKTIME_DISABLE_FLAG:
            return False  # the input has no relative lock time
        required, actual = sequence & _SEQUENCE_LOCK_BITS, tx_sequence & _SEQUENCE_LOCK_BITS
        # Blocks can't be compared with 512-second units: both must use the same one.
        if (required < SEQUENCE_LOCKTIME_TYPE_FLAG) != (actual < SEQUENCE_LOCKTIME_TYPE_FLAG):
            return False
        return required <= actual
