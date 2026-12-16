"""A from-scratch Bitcoin implementation in Python.

Subpackages: ``ecc`` (secp256k1 keys and signatures), ``hash``, ``script``, ``tx``
(transactions, parsing and fetching them from a node), ``block`` and ``utils``.

Typical usage example:

    tx = anyio.run(get_parsed_transaction, txid)
    tx.fee(anyio.run(input_values, tx))
"""


def main() -> None:
    print("Hello from btcv2-impl!")
