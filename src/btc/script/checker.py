"""What the interpreter asks the spending transaction: signatures and lock times.

The interpreter knows scripts, not transactions. The opcodes that look at the spending
transaction (the CHECKSIG family, CHECKLOCKTIMEVERIFY, CHECKSEQUENCEVERIFY) ask a
``SignatureChecker`` instead. This base class answers no to everything, like Core's
BaseSignatureChecker, so a script run without a transaction fails those checks.
``TransactionSignatureChecker`` in btc.tx.checker answers for a real input.

Typical usage example:

    eval_script(stack, script)  # signature checks fail: no transaction
    checker = TransactionSignatureChecker(tx, index=0, amount=prev_output.value)
    verify_script(script_sig, script_pubkey, witness, flags, checker)
"""

from btc.script.flags import SigVersion
from btc.script.script import Script

__all__ = ["SignatureChecker"]


class SignatureChecker:
    """Answers the interpreter's questions about the spending transaction; this one says no."""

    __slots__ = ()  # so subclasses with slots (TransactionSignatureChecker) get no __dict__

    def check_ecdsa_signature(
        self, sig: bytes, pubkey: bytes, script_code: Script, sig_version: SigVersion
    ) -> bool:
        """True if sig is pubkey's signature of the spending input.

        Args:
            sig: The signature from the stack: DER, then the sighash type byte.
            pubkey: The SEC-encoded public key from the stack.
            script_code: The script the signature commits to.
            sig_version: BASE for legacy scripts, WITNESS_V0 for SegWit v0.
        """
        return False

    def check_lock_time(self, lock_time: int) -> bool:
        """True if the transaction's lock time has reached lock_time (CHECKLOCKTIMEVERIFY)."""
        return False

    def check_sequence(self, sequence: int) -> bool:
        """True if the input's relative lock time has reached sequence (CHECKSEQUENCEVERIFY)."""
        return False
