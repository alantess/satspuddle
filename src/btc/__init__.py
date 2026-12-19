"""A from-scratch Bitcoin implementation in Python.

Subpackages: ``hash``, ``script`` (parsing and reading scripts), ``tx`` (transactions,
parsing and fetching them from a node), ``block`` (blocks and fees), ``mempool`` and ``utils``.

Typical usage example:

    tx = anyio.run(get_parsed_transaction, txid)
    tx.fee(anyio.run(input_values, tx))
"""


def main() -> None:
    print("Hello from btcv2-impl!")
