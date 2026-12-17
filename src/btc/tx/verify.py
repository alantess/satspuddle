"""Transaction verification: run each input's scripts against the output it spends.

Optional on top of the data model: parsing a transaction doesn't import the script
interpreter or the signature code; this module does. SegWit and Taproot inputs raise
NotImplementedError for now.

Typical usage example:

    prev = await prev_outputs(tx)
    verify_transaction(tx, prev)
    verify_input(tx, 0, prev[0], flags=STANDARD_FLAGS)
"""

from collections.abc import Sequence

from btc.script.errors import ScriptError
from btc.script.flags import MANDATORY_FLAGS, ScriptFlags
from btc.script.interpreter import verify_script
from btc.tx.checker import TransactionSignatureChecker
from btc.tx.transaction import CoinbaseInput, Transaction, TxOut
from btc.utils.log import get_logger, log_error

__all__ = ["verify_input", "verify_transaction"]

log = get_logger("verify")


def verify_transaction(
    tx: Transaction, prev_outputs: Sequence[TxOut], flags: ScriptFlags = MANDATORY_FLAGS
) -> bool:
    """Check the fee isn't negative and every input unlocks the output it spends.

    Args:
        tx: The transaction; not a coinbase, which is checked with its block.
        prev_outputs: The output each input spends, in input order.
        flags: The script rules to enforce; by default every soft fork.
    """
    if tx.is_coinbase:
        raise log_error(log, ValueError("a coinbase transaction is checked with its block"))
    if len(prev_outputs) != tx.tx_in_count:
        expected, got = tx.tx_in_count, len(prev_outputs)
        raise log_error(log, ValueError(f"expected {expected} previous outputs, got {got}"))
    fee = tx.fee([prev_output.value for prev_output in prev_outputs])
    if fee < 0:  # creates money out of nothing
        log.debug("tx %s spends %d sat more than its inputs hold", tx.id(), -fee)
        return False
    return all(
        verify_input(tx, i, prev_output, flags) for i, prev_output in enumerate(prev_outputs)
    )


def verify_input(
    tx: Transaction, index: int, prev_output: TxOut, flags: ScriptFlags = MANDATORY_FLAGS
) -> bool:
    """Check that tx.inputs[index] unlocks prev_output's script.

    Args:
        tx: The spending transaction.
        index: The input's position; the signature hash depends on it.
        prev_output: The output that input spends.
        flags: The script rules to enforce; by default every soft fork.
    """
    if not 0 <= index < tx.tx_in_count:
        raise log_error(log, IndexError(f"input {index} of {tx.tx_in_count}"))
    tx_in = tx.inputs[index]
    if isinstance(tx_in, CoinbaseInput):
        raise log_error(log, ValueError("a coinbase input spends no output"))
    checker = TransactionSignatureChecker(tx, index, prev_output.value)
    try:
        verify_script(tx_in.script_sig, prev_output.script_pubkey, tx_in.witness, flags, checker)
    except ScriptError as e:
        log.debug("tx %s input %d is invalid: %s", tx.id(), index, e)
        return False
    return True
