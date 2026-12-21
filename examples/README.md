# Examples

Run these from the project's root folder, with [the node set up](../README.md#install-and-set-up).

## `store_blocks.py`

**When to use it:** you want blocks, fees or the mempool on disk, to query later without the node.

```bash
uv run python examples/store_blocks.py backfill 840000 849999 data/ --procs 8  # past blocks
uv run python examples/store_blocks.py follow data/                            # new blocks, mempool, estimates
uv run python examples/store_blocks.py snapshot data/ --every 3600             # the whole mempool, hourly
uv run python examples/store_blocks.py compact data/                           # merge the files
uv run python examples/store_blocks.py show data/                              # what's stored
```

- `backfill` skips stored blocks. More `--procs` are faster: 8 blocks/s with 1, 40 with 8 ([chart](../docs/backfill.png)).
- `follow` and `snapshot` only see the mempool and fee estimates while they run: the node keeps no history of either.
- `follow` stores the fee estimates every minute and at each block. `--every 30` makes that every 30 seconds.
- Run `compact` while nothing else is writing.

Read it back:

```python
from satspuddle.utils.storage import Table, load_blocks, load_range

blocks = load_blocks("data/", 840_000, 840_999).collect()  # one row per block, with its fees
fees = load_range("data/", Table.TX_FEES, 840_000, 840_009).collect()
```

| Table            | One row per                       | Columns                                                                                                                                      |
| ---------------- | --------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------- |
| `blocks`         | block                             | height, hash, prev_hash, time, bits, difficulty, tx_count, size, weight, …                                                                   |
| `block_fees`     | block                             | height, subsidy, total_fee, total_weight, min / max / avg fee rate, fee-rate percentiles (10, 25, 50, 75, 90)                                |
| `tx_fees`        | non-coinbase transaction          | height, txid, fee (sats), weight                                                                                                             |
| `mempool_stats`  | block, the mempool just before it | height, time, count, total_vsize, total_fee, fee-rate percentiles (sat/vB), vsize at or above each `FEERATE_LEVELS` rate (0.1 to 100 sat/vB) |
| `mempool_health` | block                             | height, block_weight, mempool_txs_weight (how much of that weight was in the mempool first)                                                  |
| `mempool_txs`    | transaction leaving the mempool   | height (the block it left in, or the next), txid, fee, vsize, weight, entry_time, exit_time, mined, …                                        |
| `mempool`        | waiting transaction, per snapshot | height (the next block), time, txid, fee, vsize, weight, entry_time, …                                                                       |
| `fee_estimates`  | estimator and target, each minute | height (the next block), time, estimator, target (blocks asked for), blocks (answered for), economical, conservative (sat/vB)                |

Every time is in Unix seconds. `pl.from_epoch("time")` turns a column into dates and times (UTC).

`fee_estimates` holds the answers of the node's own two estimators, each with a lower (economical) and a higher (conservative) fee rate:

- `block_policy`: learned from how long past transactions took to confirm.
- `mempool_policy`: read off the block the node would mine right now. The node only gives it while at least 75% of the last 6 blocks' weight was in its mempool first. Otherwise `follow` logs an error, stores no row for it, and goes on.

## `examples.py`

**When to use it:** you want a quick look at live data, one transaction, one block, or the C++ core.

```bash
uv run python examples/examples.py mempool --count 5  # the next 5 new transactions
uv run python examples/examples.py blocks --count 1   # the next new block (one every ~10 minutes)
uv run python examples/examples.py tx 452c629d67e41baec3ac6f04fe744b4b9617f8f859c63b3002f8684e7a4fee03
uv run python examples/examples.py block 170
uv run python examples/examples.py core               # load a block range, then look around in it
```

`core` needs the node's block files on this machine ([the C++ core](../core/README.md)).
