# SatsPuddle

A pipeline to your bitcoin node. Backfill and follow blocks, fees, and mempool state from your own node ➡️ store it as Arrow data ➡️ query offline.

There are two ways to read the node. Pick by where it runs:

| Your node runs on… | Use                            | It reads               | Speed                      |
| ------------------ | ------------------------------ | ---------------------- | -------------------------- |
| any machine        | **Python**                     | RPC, REST and ZMQ      | 66 blocks/s, 16 processes  |
| this machine       | **[C++ core](core/README.md)** | the node's block files | 7,088 blocks/s, 16 threads |

Both come in one package, the C++ core built in. New blocks and the mempool always come through Python.

## Prerequisites

- **Linux (x86-64) and Python 3.14**
- **Bitcoin Core 32 or newer**: a synced mainnet node, not pruned
- **Building from source only**: a C++ compiler, `make` and `perl` ([details](#building-from-source))

## Install and set up

1. Install the package:

   ```bash
   pip install satspuddle    # or: uv add satspuddle
   ```

   Or, to work on the code, clone it and let [uv](https://docs.astral.sh/uv/) build it:

   ```bash
   git clone https://github.com/alantess/satspuddle && cd satspuddle
   uv sync                   # builds the C++ core: minutes the first time, seconds after
   ```

2. Add this to the node's `bitcoin.conf` and restart the node:

   ```ini
   server=1                                # RPC
   rest=1                                  # REST: raw blocks, for the backfill
   txindex=1                               # look up any transaction by its id
   zmqpubrawblock=tcp://127.0.0.1:28332    # ZMQ: live notifications
   zmqpubrawtx=tcp://127.0.0.1:28333
   zmqpubhashblock=tcp://127.0.0.1:28334
   zmqpubsequence=tcp://127.0.0.1:28335
   ```

3. Node on this machine? Nothing else to set, the defaults find it. Otherwise, see the next section.

### Node on another machine

On the node's machine, use `0.0.0.0` instead of `127.0.0.1` in the `zmqpub` lines and add:

```ini
rpcbind=0.0.0.0
rpcallowip=192.168.1.0/24    # who may connect: your network
rpcauth=...                  # a login, made with Bitcoin Core's share/rpcauth/rpcauth.py
```

On this machine:

```bash
export BTC_RPC_HOST=192.168.1.20
export BTC_RPC_USER=alice
export BTC_RPC_PASSWORD_FILE=~/.bitcoin-password    # a file with only the password in it
```

Only do this on a network you trust: nothing is encrypted, and REST and ZMQ ask for no password.

### All settings

| Variable                                                                     | Default                              | Meaning                                                                 |
| ---------------------------------------------------------------------------- | ------------------------------------ | ----------------------------------------------------------------------- |
| `BTC_RPC_HOST`, `BTC_RPC_PORT`                                               | `127.0.0.1`, `8332`                  | where the node is; REST uses the same port                              |
| `BTC_RPC_USER`, `BTC_RPC_PASSWORD_FILE`                                      |                                      | the login; set both or neither                                          |
| `BTC_RPC_COOKIE_FILE`                                                        | `~/.bitcoin/.cookie`                 | the login when those two aren't set                                     |
| `BTC_RPC_MAX_CONCURRENCY`                                                    | `32`                                 | most calls sent at once; keep it under the node's limit (80 by default) |
| `BTC_ZMQ_RAWBLOCK`, `BTC_ZMQ_RAWTX`, `BTC_ZMQ_HASHBLOCK`, `BTC_ZMQ_SEQUENCE` | `tcp://<BTC_RPC_HOST>:28332`–`28335` | where the ZMQ notifications come from                                   |

### Building from source

pip builds the package itself when there is no wheel for your system, and `uv sync` always does. That needs:

| What            | Version                  | Where it comes from                                              |
| --------------- | ------------------------ | ---------------------------------------------------------------- |
| C++ compiler    | GCC 14 or newer (C++23)  | your system; pick one with `CXX`, e.g. `CXX=g++-15`              |
| `make`, `perl`  | any                      | your system; they build OpenSSL                                  |
| CMake, Ninja    | CMake 3.30 or newer      | PyPI, during the build                                           |
| Conan, nanobind | Conan 2.35, nanobind 3.1 | PyPI, during the build                                           |
| OpenSSL         | 3.5, for SHA-256         | Conan builds it once (a few minutes) and keeps it in `~/.conan2` |

## Run the tests

From a clone:

```bash
uv run pytest           # the live tests fail without the node
uv run ruff format .    # format the code, as CI checks
```

`uv run` rebuilds the C++ core first if a C++ file changed.

## Release

1. Raise `version` in `pyproject.toml` and commit.
2. Tag it and push the tag:

   ```bash
   git tag v0.2.0 && git push origin v0.2.0
   ```

   The [Release workflow](.github/workflows/release.yml) builds the Linux wheel (C++ core inside) and the source package, tests the wheel, and publishes both to PyPI.

Once, before the first release: on PyPI, add a trusted publisher for this repository, with workflow `release.yml` and environment `pypi`.

## Use it

| I want to…                                                                        | Go to                                                     |
| --------------------------------------------------------------------------------- | --------------------------------------------------------- |
| store blocks, fees, the mempool and fee estimates on disk, and query them offline | [examples/](examples/README.md): `store_blocks.py`        |
| see live transactions and blocks, or look one up                                  | [examples/](examples/README.md): `examples.py`            |
| load thousands of blocks into memory, fast                                        | [core/](core/README.md): the C++ core                     |
| watch the mempool in the terminal, or check the C++ core                          | [scripts/](scripts/README.md)                             |
| read and build Bitcoin scripts                                                    | [src/satspuddle/script/](src/satspuddle/script/README.md) |

For your own code, `import satspuddle`: most of its modules start with a short usage example, and the C++ core is `satspuddle.satspuddle_core`.

## Performance

![Parsing speed in blocks per second: RPC 7.6, REST 9.2, ZMQ 11.5, REST with 16 processes 66.5, C++ core 545 with 1 thread and 7,088 with 16](docs/parse_speed.png)

![Read and write speed in MB/s. Reading blocks: RPC 40, REST 99, ZMQ 2,414, C++ core 12,377 with 1 thread and 122,057 with 16. Writing fee rows: Python 269, C++ core 1,159 and 5,802, saving to the drive 1,431](docs/read_write_speed.png)

- **C++ core**: 71x faster than RPC with 1 thread, 927x with 16 ([more](core/README.md#performance)).
- **Python backfill**, from fetching to saving: 8 blocks/s with 1 process, 48 with 16 ([chart](docs/backfill.png)).
- RPC, REST and the backfill were measured with the node on another machine (LAN).

Measure it yourself:

```bash
uv run python benchmarks/block_speed_chart.py    # redraws the two charts above, ~4 minutes
uv run pytest benchmarks/                        # quick timings of single steps
```

<sub>_Released under the [MIT License](LICENSE)._</sub>
