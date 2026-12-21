"""SatsPuddle: blocks, fees, the mempool and fee estimates from your own Bitcoin node.

Subpackages: ``hash``, ``script`` (parsing and reading scripts), ``tx`` (transactions,
parsing and fetching them from a node), ``block`` (blocks and fees), ``mempool`` and ``utils``.
``satspuddle_core`` is the C++ core: it loads blocks straight from the node's block files.

Typical usage example:

    tx = anyio.run(get_parsed_transaction, txid)
    tx.fee(anyio.run(input_values, tx))
"""


def main() -> None:
    print("SatsPuddle: see README.md, examples/ and scripts/ for what to run.")
