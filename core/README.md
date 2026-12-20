# SatsPuddle Core

- Eliminate Python CPU bottlenecks: Replaces the slow Python backfill work (block parsing, transaction ID hashing, weight calculations, and fee stats) with a multi-threaded C++ extension.
- Read Bitcoin Core files directly: Ingests raw blk*.dat and rev*.dat files straight from disk rather than fetching data over slower network RPC/REST calls.
- Hit high throughput within strict memory limits: Targets at least 1,500 blocks/s cold (16 threads) and 800 blocks/s warm (1 thread) while capping total memory usage under 1 GB.
- Guarantee exact data parity: Produces three tables (blocks, tx_fees, and block_fees) that are row-for-row identical to the existing Python implementation, exported directly to Polars via zero-copy Apache Arrow.
- Keep the scope focused: Leaves live chain following (follow), RPC/ZMQ networking, disk storage, and the Block/Transaction classes in Python

## Build

C++23, built with CMake and Ninja; Conan gets the dependencies (nanobind and OpenSSL). `uv sync`
installs all three tools, so you only need GCC 15, `make` and `perl` (the last two build OpenSSL,
once). From `core/`:

```bash
uv run conan build . -pr:a ./conan.profile --build=missing  # first time, or new dependencies
uv run cmake --build build                                  # after each C++ change
```

Both write the module to `src/btc/satspuddle_core.so`. To use another compiler or C++ version,
edit `conan.profile`. After changing a version in `conanfile.py`, update the pinned versions:

```bash
uv run conan lock create . -pr:a ./conan.profile --build=missing --lockfile-clean
```

## Python API

```python
from pathlib import Path

import polars as pl

from btc.satspuddle_core import BlockPipeline

with BlockPipeline(Path.home() / ".bitcoin/blocks", range(840_000, 841_000)) as pipeline:
    for batch in pipeline:  # in height order
        fees = pl.DataFrame(batch.tx_fees)
```

`BlockPipeline(blocks_dir, heights, *, threads=None, min_depth=6)`

- `blocks_dir`: the node's `blocks` folder (not a pruned node's).
- `heights`: increasing, gaps allowed.
- `threads`: 1 to 64; by default one per CPU, up to 16.
- `min_depth`: how many blocks must be on top of the highest height.

Each batch has three tables and a list. Columns are `Int64` unless noted, amounts are in
satoshis, and fee rates are whole sat/vB, rounded down.

| Batch field  | One row per              | Columns |
| ------------ | ------------------------ | ------- |
| `blocks`     | block                    | `height`, `hash`, `prev_hash`, `merkle_root` (hex strings), `version`, `time` (Unix seconds), `bits`, `nonce`, `difficulty` (`Float64`), `tx_count`, `size`, `base_size` (bytes without witness data), `weight` |
| `tx_fees`    | non-coinbase transaction | `height`, `txid` (hex string), `fee`, `weight` |
| `block_fees` | block                    | `height`, `tx_count` (with the coinbase), `subsidy`, `total_fee`, `total_weight` (without the coinbase), `min_feerate`, `max_feerate`, `avg_feerate`, `feerate_percentiles` (list: 10th, 25th, 50th, 75th, 90th, by weight) |
| `refused`    | height that failed       | a list of `(height, reason)`; these heights are in none of the tables |

Bad arguments or unusable block files raise `ValueError`; a file that can't be read raises
`OSError`.

Not exposed: scripts, addresses, and individual inputs and outputs.
