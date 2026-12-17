"""A from-scratch Bitcoin implementation in Python.

Subpackages: ``ecc`` (ECDSA signatures and verification), ``hash``, ``script``, ``tx``
(transactions, parsing and fetching them from a node), ``block`` and ``utils``.

Typical usage example:

    tx = anyio.run(get_parsed_transaction, txid)
    tx.fee(anyio.run(input_values, tx))
"""


def main() -> None:
    print("Hello from btcv2-impl!")
