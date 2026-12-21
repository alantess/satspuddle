# SatsPuddle Core

Reads blocks and their fees straight from your node's files in C++, and hands them to Python as tables.

`blk*.dat` and `rev*.dat` ➡️ find the blocks ➡️ parse and hash them ➡️ build Arrow tables ➡️ Polars, without copying

- **Fast**: no RPC, no network, and many blocks at once ([numbers](#performance)).
- **Exact**: the same tables as the Python code, row for row.
- **Past blocks only**: new blocks, the mempool and saving to disk stay in Python ([examples](../examples/README.md)).

## Prerequisites

- **The node's `blocks` folder on this machine**, readable by your user: mainnet, not pruned. The node can keep running, and RPC, REST and ZMQ can be off.
- **The satspuddle package**: it has the core built in.

## Install and set up

`pip install satspuddle` gets it ready to use. In a clone, `uv sync` builds it, and `uv run` rebuilds it whenever a C++ file changed. Building needs [a C++ compiler, `make` and `perl`](../README.md#building-from-source).

How the build works:

- `pyproject.toml` hands the build to [scikit-build-core](https://scikit-build-core.readthedocs.io), which runs CMake on `core/`, into `build/cp314-cp314-linux_x86_64/`.
- CMake runs Conan by itself (`cmake/conan_provider.cmake`), which gets OpenSSL as pinned in `conanfile.py` and `conan.lock`. nanobind comes from PyPI.
- To use another compiler, set `CXX` before building, e.g. `CXX=g++-15 uv sync`.
- After changing a version in `conanfile.py`, update the pin, from `core/`:

  ```bash
  uv run conan lock create . --lockfile="" --lockfile-out conan.lock \
    -s compiler=gcc -s compiler.version=15 -s compiler.libcxx=libstdc++11 -s compiler.cppstd=23
  ```

## Run the tests

From the project's root folder:

```bash
uv run pytest tests/test_core.py  # on small made-up block files, no node needed
scripts/check_core.py             # on your node's real blocks, compared with Python
```

To load blocks without Python (for timings, or a run under a sanitizer), also from the root folder:

```bash
uv run cmake -S core -B build/dev -G Ninja           # once
uv run cmake --build build/dev --target check
build/dev/tools/check ~/.bitcoin/blocks 840000 1000  # folder, first height, count [threads] [min_depth]
```

## Use it

```python
from pathlib import Path

import polars as pl

from satspuddle.satspuddle_core import BlockPipeline

with BlockPipeline(Path.home() / ".bitcoin/blocks", range(840_000, 841_000)) as pipeline:
    for batch in pipeline:  # in height order
        fees = pl.DataFrame(batch.tx_fees)
        for height, reason in batch.refused:  # blocks it couldn't load
            print(height, reason)
```

Nothing is saved to disk: keep the tables you need, or save them, e.g. `fees.write_ipc("fees.arrow")`.

To try it without writing code, run `uv run python examples/examples.py core` from the project's root folder.

| Argument     | Default               | Meaning                                                         |
| ------------ | --------------------- | --------------------------------------------------------------- |
| `blocks_dir` |                       | the node's `blocks` folder                                      |
| `heights`    |                       | which blocks: increasing, gaps allowed                          |
| `threads`    | one per CPU, up to 16 | 1 to 64                                                         |
| `min_depth`  | 6                     | how many blocks must be on top of the highest height, 0 or more |

Each batch has three tables and a list. Columns are `Int64` unless noted, amounts are in satoshis, and fee rates are whole sat/vB, rounded down.

| Batch field  | One row per              | Columns                                                                                                                                                                                                                     |
| ------------ | ------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `blocks`     | block                    | `height`, `hash`, `prev_hash`, `merkle_root` (hex strings), `version`, `time` (Unix seconds), `bits`, `nonce`, `difficulty` (`Float64`), `tx_count`, `size`, `base_size` (bytes without witness data), `weight`             |
| `tx_fees`    | non-coinbase transaction | `height`, `txid` (hex string), `fee`, `weight`                                                                                                                                                                              |
| `block_fees` | block                    | `height`, `tx_count` (with the coinbase), `subsidy`, `total_fee`, `total_weight` (without the coinbase), `min_feerate`, `max_feerate`, `avg_feerate`, `feerate_percentiles` (list: 10th, 25th, 50th, 75th, 90th, by weight) |
| `refused`    | height that failed       | a list of `(height, reason)`; these heights are in none of the tables                                                                                                                                                       |

- Bad arguments or unusable block files raise `ValueError`; a file that can't be read raises `OSError`.
- Not included: scripts, addresses, and single inputs and outputs.

## Performance

| Threads      | Blocks/s | Peak memory |
| ------------ | -------- | ----------- |
| 1            | 590      | 320 MB      |
| 16 (default) | 7,832    | 570 MB      |
| 48           | 16,677   | 1.3 GB      |

Blocks 840,000–844,999, already in the OS's cache, on a Threadripper 7960X (24 cores). The memory includes Python and Polars.

- **The whole chain** (980,960 blocks, 792 GB) loads in under 3 minutes with 16 threads.
- **Not cached yet?** Then the drive sets the pace: about 4.5 GB/s on a Samsung 990 PRO, or 2,300 to 3,600 blocks/s. More threads don't help there.
- **Memory** stays under 1 GB with 16 threads, even for the whole chain, if you let each batch go. Keeping every table adds about 0.35 MB per block.
- **Load one long range** rather than many short ones: each new `BlockPipeline` first spends about 0.25 s finding the blocks.

Compared with RPC, REST and ZMQ: [the project's charts](../README.md#performance).

## How the code is organized

| Folder            | What it does                                                |
| ----------------- | ----------------------------------------------------------- |
| `index/`          | finds the blocks in the files and puts them in height order |
| `block/`, `hash/` | parse a block and compute its ids and fees                  |
| `arrow/`          | builds the tables                                           |
| `pipeline/`       | runs the threads and returns the batches in order           |
| `python/`         | the Python module                                           |
| `tools/`          | `check`: loads blocks without Python                        |
| `cmake/`          | runs Conan from CMake                                       |
