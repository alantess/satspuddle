# SatsPuddle

- Bitcoim implementation that parses transactions + blocks and checks them against your own node.
- Provides an data API that pull blocks, fee stats, mempool snapshot from the node over RPC, REST, and ZMQ and stores them on disk.

# Why SatsPuddle

- You get clean, verified Bitcoin data from your own node, fast, in a form that is easy to read and replay.
  - ✅ Validation against your Node -> Blocks, txid, merkle root, and per block fee == getblockstats
  - ✅ Speed: Fetching over REST binary instead of JSON-RPC. Backfull can exceed 40+ blocks/s
  - ✅ Fill Gaps: You get per tx fees, fee rates, sizes, and weights per block or a history of the mempool
  - ✅ Offline: Data lands as compressed arrow files you can query with polar.
  - ✅ Tiny: Think of take what you need and go. You only grab the data that you need and skip the rest.

# Prerequisites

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
uv run python examples/store_blocks.py compact data/                          # merge each table's files (while idle)
uv run python examples/store_blocks.py show data/                             # what's stored, with read times
```

For how `--procs`, `--threads` and `--jobs` affect backfill speed, with and without the
GIL, see [Backfill performance](#backfill-performance) and the
[chart](docs/backfill.png).

Each table is a folder of zstd-compressed Arrow IPC files under the root. The mempool
tables fill only while `follow` runs: the node keeps no mempool history.

| Table           | One row per                       | Columns                                                                                                             |
| --------------- | --------------------------------- | ------------------------------------------------------------------------------------------------------------------- |
| `blocks`        | block                             | height, hash, prev_hash, time, bits, difficulty, tx_count, size, weight, …                                          |
| `block_fees`    | block                             | height, subsidy, total_fee, total_weight, min / max / avg fee rate, fee-rate percentiles (10, 25, 50, 75, 90)       |
| `tx_fees`       | non-coinbase transaction          | height, txid, fee (sats), weight                                                                                    |
| `mempool_stats` | block, the mempool just before it | height, time, count, total_vsize, total_fee, fee-rate percentiles (float sat/vB), vsize above 0.5…100 sat/vB        |
| `mempool_txs`   | transaction leaving the mempool   | height (the block it left in, or the next), txid, fee, vsize, weight, entry_time, entry_height, exit_time, mined, … |

```python
from btc.utils.storage import Table, load_blocks, load_range

blocks = load_blocks("data/", 840_000, 840_999).collect()  # header + fees (+ mempool_*) per block
fees = load_range("data/", Table.TX_FEES, 840_000, 840_009).collect()
```

### Backfill performance

![Backfill throughput: processes and free-threaded threads scale to ~40–48 blocks/s, threads with the GIL stay at 6–8](docs/backfill.png)

Each point is the median of 3 backfills of blocks 840,000–840,999 into an empty folder, on
an AMD Ryzen Threadripper 7960X (24 cores / 48 threads, 123 GiB RAM) with Bitcoin Core
31.1 on the same machine. What to expect on yours:

- **One worker does ~8 blocks/s**, whatever the Python. The work is mostly parsing and fee
  math, so it is CPU-bound in Python.
- **`--procs N` scales on any Python**, up to ~40–48 blocks/s at 8–16 processes. Past that
  the node's REST server is the limit, and runs vary by ±20%.
- **`--threads N` scales only on free-threaded Python** (`python3.14t`): 40 blocks/s at 16
  threads, in one process. With the GIL, threads take turns and get slower as you add them.
- **`--jobs` (blocks in flight per worker) matters little past 2.** The default of 8 is fine.

A rough guide: start with `--procs` at about a third of your cores, and stop raising it
once blocks/s stops climbing. To reproduce the chart on your machine (it needs a
with-GIL and a free-threaded Python, each with this project installed):

```bash
UV_PROJECT_ENVIRONMENT=.venv-gil uv sync --python 3.14
UV_PROJECT_ENVIRONMENT=.venv-ft uv sync --python 3.14t
uv run python benchmarks/backfill_chart.py --gil .venv-gil/bin/python --nogil .venv-ft/bin/python
```

What's planned next, phase by phase, is in [ROADMAP.md](ROADMAP.md).

## Directory structure

```
src/btc/
├── ecc/                  signatures (only verification imports this)
│   ├── ecdsa.py          public keys and ECDSA verification over secp256k1 (OpenSSL)
│   ├── signature.py      ECDSA signatures: strict and lax DER parsing, serialization
│   └── constants.py      group order N, SEC key sizes
├── hash/
│   ├── hashes.py         sha256, double_sha256, hash160, ripemd160, sha1
│   ├── base58.py         Base58 and Base58Check
│   └── merkle.py         Merkle root, with Core's duplicate-pair (mutation) check
├── script/               Bitcoin Script (see script/README.md and script/TODO.md)
│   ├── script.py         Script, ScriptWitness, ScriptNum, templates, opcode reading and asm
│   ├── interpreter.py    eval_script and verify_script (Core's EvalScript, VerifyScript)
│   ├── ops.py            one handler per opcode
│   ├── sigencoding.py    signature and key encoding rules (BIP 66, low S, hash types)
│   ├── checker.py        SignatureChecker: the interpreter's questions to the transaction
│   ├── errors.py         ScriptError and Core's error codes
│   ├── flags.py          verification flags, SigVersion
│   └── constants.py      opcodes and script limits
├── tx/                   transactions
│   ├── transaction.py    data model: Transaction, TxIn, CoinbaseInput, TxOut, Outpoint
│   ├── parser.py         raw bytes to Transaction, legacy and SegWit formats
│   ├── fetch.py          fetch transactions from the node (cached)
│   ├── sighash.py        legacy signature hash (what a signature signs)
│   ├── checker.py        TransactionSignatureChecker: signatures and lock times of an input
│   ├── verify.py         verify_transaction, verify_input (optional: runs the interpreter)
│   └── constants.py      sighash types, SegWit marker and flag, coinbase limits
├── block/
│   ├── block.py          Block and BlockHeader: parse, serialize, weight, Merkle check, difficulty
│   ├── fees.py           per-tx fees and per-block fee stats, matching getblockstats
│   └── constants.py      header size, weight limit, proof-of-work constants
├── mempool/
│   ├── mempool.py        MempoolEntry, MempoolExit, mempool stats (fee-rate percentiles, vsize above)
│   └── tracker.py        MempoolTracker: seed over RPC, follow ZMQ sequence events, one update per block
└── utils/
    ├── rpc.py            async JSON-RPC and REST client for Bitcoin Core
    ├── zmq_client.py     async subscriber for the node's ZMQ notifications
    ├── storage.py        DataBuffer writing tables as Arrow files; load_range, load_blocks, compact
    ├── constants.py      integer bounds (INT32_MIN, UINT32_MAX, …), HASH_SIZE, COIN
    ├── helpers.py        shared checks and reads: check_range, check_size, read_exact
    ├── encoding.py       little-endian integers and varints (CompactSize)
    ├── cache.py          LRU cache for async functions
    └── log.py            Rich-based logging, log_error helper
examples/                 examples.py (ZMQ + RPC lookups), store_blocks.py (backfill / follow / compact / show)
tests/                    pytest suite, one file per module, plus live checks against the node
benchmarks/               pytest-benchmark timings; backfill_chart.py (the chart above)
docs/                     backfill.png and the results behind it (backfill.json)
.github/workflows/ci.yml  CI on a self-hosted runner: a formatting check and the tests
```

<sub>_Released under the [MIT License](LICENSE)._</sub>
