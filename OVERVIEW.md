# SatsPuddle Overview

**A tour of the code: what it does, where things live, and where to start reading.**

## What it does

SatsPuddle is a Bitcoin data pipeline for a local Bitcoin Core node. It:

- Reads and parses blocks and transactions.
- Computes block and transaction fees, and fee-rate statistics.
- Tracks live mempool additions and removals through ZMQ.
- Stores block, mempool and fee-estimate data as Arrow (IPC) files that Polars reads.
- Provides a C++/nanobind core that reads Bitcoin Core's `blk*.dat` and `rev*.dat` files directly, so historical blocks need no RPC at all.

_It supports Python 3.14 and Linux; the C++ core uses C++23. The data model and storage format are in the [README](README.md)._

## How it is organized

| Path                                            | What's in it                                                              |
| ----------------------------------------------- | ------------------------------------------------------------------------- |
| [`src/satspuddle/`](src/satspuddle)             | the published Python package                                              |
| ➡️ [`tx/`](src/satspuddle/tx)                   | transaction models, serialization, parsing, and fetching over RPC         |
| ➡️ [`block/`](src/satspuddle/block)             | block headers, blocks and fee calculations                                |
| ➡️ [`hash/`](src/satspuddle/hash)               | SHA-256, Merkle roots and Base58                                          |
| ➡️ [`script/`](src/satspuddle/script)           | Bitcoin script parsing and script numbers                                 |
| ➡️ [`mempool/`](src/satspuddle/mempool)         | mempool snapshots, live tracking, fee estimates and health                |
| ➡️ [`utils/`](src/satspuddle/utils)             | RPC and ZMQ clients, Arrow storage, caching, logging, encoding, constants |
| [`core/`](core)                                 | the native C++ implementation                                             |
| ➡️ [`index/`](core/index)                       | maps heights to block and undo files                                      |
| ➡️ [`block/`](core/block), [`hash/`](core/hash) | native parsing and hashing                                                |
| ➡️ [`arrow/`](core/arrow)                       | builds the Arrow tables                                                   |
| ➡️ [`pipeline/`](core/pipeline)                 | threaded batch loading, in order                                          |
| ➡️ [`python/`](core/python)                     | the nanobind bridge that exposes `satspuddle_core`                        |
| [`examples/`](examples)                         | runnable RPC, ZMQ, backfill and C++ demonstrations                        |
| [`scripts/`](scripts)                           | live mempool view, and checks that the core matches Python                |
| [`tests/`](tests)                               | unit and integration tests, including made-up block files                 |
| [`benchmarks/`](benchmarks)                     | backfill and parsing timings                                              |
| [`pyproject.toml`](pyproject.toml)              | dependencies, build settings, the package's command and test settings     |

## Main entry points

- [`examples/store_blocks.py`](examples/store_blocks.py): backfill historical blocks, follow live blocks and the mempool, snapshot mempool data, compact files, and show stored tables.
- [`examples/examples.py`](examples/examples.py): watch the mempool and blocks live, look up a transaction or block, and load blocks with the C++ core interactively.
- [`satspuddle_core.BlockPipeline`](core/README.md#use-it): the native API for loading historical blocks.
- [`DataBuffer`](src/satspuddle/utils/storage.py): the Python queue and Arrow writer behind every storage workflow.

## Suggested reading path

1. [README](README.md): what it can do, setup and usage.
2. [`transaction.py`](src/satspuddle/tx/transaction.py) ➡️ [`parser.py`](src/satspuddle/tx/parser.py): the Bitcoin data model.
3. [`block.py`](src/satspuddle/block/block.py) ➡️ [`fees.py`](src/satspuddle/block/fees.py): block parsing and the fee data derived from it.
4. [`rpc.py`](src/satspuddle/utils/rpc.py) ➡️ [`zmq_client.py`](src/satspuddle/utils/zmq_client.py): talking to the node.
5. [`tracker.py`](src/satspuddle/mempool/tracker.py): the state machine for live mempool and block updates.
6. [`storage.py`](src/satspuddle/utils/storage.py): row conversion, buffering, Arrow files, deduplication and reads.
7. [`store_blocks.py`](examples/store_blocks.py): the whole backfill and follow flow, end to end.
8. [core README](core/README.md) ➡️ [`bindings.cpp`](core/python/bindings.cpp) ➡️ [`pipeline.cpp`](core/pipeline/pipeline.cpp): native historical-block loading and how it reaches Python.
