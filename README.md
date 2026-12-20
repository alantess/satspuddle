# SatsPuddle

- A pipeline to your bitcoin node.
  - Backfill and follow blocks, fees, and mempool state from your own node ➡️ store it as Arrow data ➡️ query offline.

- **Python 3.14** (pinned in `.python-version`) and [uv](https://docs.astral.sh/uv/)
- **A Bitcoin Core full node** (mainnet, not pruned) with these settings in `bitcoin.conf`:
  - `server=1` to accept RPC calls
  - `rest=1` for the REST interface: raw blocks and spent outputs, used by the backfill
    (it needs no password, so keep the port off the internet)
  - `txindex=1` so any transaction can be looked up, not only wallet or mempool ones
  - `zmqpubrawblock`, `zmqpubrawtx`, `zmqpubhashblock`, `zmqpubsequence` for live
    notifications (ports 28332–28335 by default)
  - `rpcbind` / `rpcallowip` set to allow connections if the node runs on another machine
- **RPC access** to that node, configured with environment variables:

  | Variable                                                                     | Default                              | Meaning                                                                                                            |
  | ---------------------------------------------------------------------------- | ------------------------------------ | ------------------------------------------------------------------------------------------------------------------ |
  | `BTC_RPC_HOST`                                                               | `127.0.0.1`                          | node host                                                                                                          |
  | `BTC_RPC_PORT`                                                               | `8332`                               | node RPC port                                                                                                      |
  | `BTC_RPC_USER`                                                               |                                      | RPC username; set together with `BTC_RPC_PASSWORD_FILE`                                                            |
  | `BTC_RPC_PASSWORD_FILE`                                                      |                                      | file holding the RPC password                                                                                      |
  | `BTC_RPC_COOKIE_FILE`                                                        | `~/.bitcoin/.cookie`                 | used when no user and password file are set                                                                        |
  | `BTC_ZMQ_RAWBLOCK`, `BTC_ZMQ_RAWTX`, `BTC_ZMQ_HASHBLOCK`, `BTC_ZMQ_SEQUENCE` | `tcp://<BTC_RPC_HOST>:28332`–`28335` | ZMQ endpoints for live notifications (`btc.utils.zmq_client`); the node needs matching `zmqpub*` settings          |
  | `BTC_RPC_MAX_CONCURRENCY`                                                    | `32`                                 | most calls one client sends at once; keep it under the node's limit, 80 by default (`rpcthreads` + `rpcworkqueue`) |

```bash
uv sync                                  # install dependencies
uv run pytest                            # run the tests (the node tests need the node)
uv run python -m btc.tx.fetch <txid> -d  # fetch a transaction and print it decoded
uv run ruff format .                     # format the code, as CI checks
```

## Storing data

`examples/store_blocks.py` writes blocks, fees and the mempool's history to disk; readers
then load them without the node.

```bash
uv run python examples/store_blocks.py backfill 840000 849999 data/ --procs 8  # past blocks, ~40/s; skips stored heights
uv run python examples/store_blocks.py follow data/                           # new blocks + mempool, Ctrl+C to stop
uv run python examples/store_blocks.py snapshot data/ --every 3600            # every waiting transaction, hourly (~16 MB each)
uv run python examples/store_blocks.py compact data/                          # merge each table's files (while idle)
uv run python examples/store_blocks.py show data/                             # what's stored, with read times
```

For how `--procs`, `--threads` and `--jobs` affect backfill speed, with and without the
GIL, see [Backfill performance](#backfill-performance) and the
[chart](docs/backfill.png).

Each table is a folder of uncompressed Arrow IPC files under the root, memory-mapped on
read (zero-copy); a block of ~5,000 transactions takes ~0.5 MB. The `mempool_*`
tables fill only while `follow` runs: the node keeps no mempool history.

| Table           | One row per                       | Columns                                                                                                             |
| --------------- | --------------------------------- | ------------------------------------------------------------------------------------------------------------------- |
| `blocks`        | block                             | height, hash, prev_hash, time, bits, difficulty, tx_count, size, weight, …                                          |
| `block_fees`    | block                             | height, subsidy, total_fee, total_weight, min / max / avg fee rate, fee-rate percentiles (10, 25, 50, 75, 90)       |
| `tx_fees`       | non-coinbase transaction          | height, txid, fee (sats), weight                                                                                    |
| `mempool_stats` | block, the mempool just before it | height, time, count, total_vsize, total_fee, fee-rate percentiles (float sat/vB), vsize above 0.5…100 sat/vB        |
| `mempool_txs`   | transaction leaving the mempool   | height (the block it left in, or the next), txid, fee, vsize, weight, entry_time, entry_height, exit_time, mined, … |
| `mempool`       | waiting transaction, per snapshot | height (the next block), time, txid, fee, vsize, weight, entry_time, entry_height, …                                |

```python
from btc.utils.storage import Table, load_blocks, load_range

blocks = load_blocks("data/", 840_000, 840_999).collect()  # header + fees (+ mempool_*) per block
fees = load_range("data/", Table.TX_FEES, 840_000, 840_009).collect()
```

---

```bash
UV_PROJECT_ENVIRONMENT=.venv-gil uv sync --python 3.14
UV_PROJECT_ENVIRONMENT=.venv-ft uv sync --python 3.14t
uv run python benchmarks/backfill_chart.py --gil .venv-gil/bin/python --nogil .venv-ft/bin/python
```

## SatsPuddle Core [Recommended]

`btc.satspuddle_core` reads the node's black (blk\*.dat) files directly and returns Polars-ready tables.
[build it first](core/README.md#build).

```python
from pathlib import Path

import polars as pl

from btc.satspuddle_core import BlockPipeline

blocks_dir = Path.home() / ".bitcoin/blocks"
with BlockPipeline(blocks_dir, range(840_000, 841_000)) as pipeline:
    for batch in pipeline:  # in height order
        blocks = pl.DataFrame(batch.blocks)  # one row per block
        fees = pl.DataFrame(batch.tx_fees)  # one row per non-coinbase transaction
        block_fees = pl.DataFrame(batch.block_fees)  # one row per block: totals, percentiles
        for height, reason in batch.refused:  # blocks that couldn't be loaded
            print(height, reason)
```

The columns are the same as in the tables above; the full list and the options are in
[core/README.md](core/README.md#python-api).

![Parsing speed in blocks per second: RPC 7.6, REST 9.2, ZMQ 11.5, REST with 16 processes 66.5, C++ core 436 with 1 thread and 5,652 with 16](docs/parse_speed.png)

![Read and write speed in MB/s. Reading raw blocks: RPC 40, REST 99, ZMQ 2,414, C++ core 12,125 with 1 thread and 119,989 with 16. Writing fee rows: Python 269, C++ core 839 and 4,759, saving to the drive 1,431](docs/read_write_speed.png)

### Try it

Asks for a block range, loads it, shows the speed, CPU and memory used, then lets you look up
blocks and transactions:

```bash
uv run python examples/examples.py core
```

### Benchmark it yourself...

```bash
uv run python benchmarks/block_speed_chart.py
```

<sub>_Released under the [MIT License](LICENSE)._</sub>
