# btcv2_impl

A from-scratch implementation of Bitcoin in Python: finite-field and secp256k1 elliptic-curve
math, ECDSA keys and signatures, Bitcoin's hashes and encodings, and transaction parsing.
Parsed transactions are checked field by field against a live Bitcoin Core node.

## Prerequisites

- **Python 3.14** (pinned in `.python-version`) and [uv](https://docs.astral.sh/uv/)
- **A Bitcoin Core full node** (mainnet, not pruned) with these settings in `bitcoin.conf`:
  - `server=1` to accept RPC calls
  - `txindex=1` so any transaction can be looked up, not only wallet or mempool ones
  - `rpcbind` / `rpcallowip` set to allow connections if the node runs on another machine
- **RPC access** to that node, configured with environment variables:

  | Variable | Default | Meaning |
  |---|---|---|
  | `BTC_RPC_HOST` | `127.0.0.1` | node host |
  | `BTC_RPC_PORT` | `8332` | node RPC port |
  | `BTC_RPC_USER` | | RPC username; set together with `BTC_RPC_PASSWORD_FILE` |
  | `BTC_RPC_PASSWORD_FILE` | | file holding the RPC password |
  | `BTC_RPC_COOKIE_FILE` | `~/.bitcoin/.cookie` | used when no user and password file are set |
  | `BTC_ZMQ_RAWBLOCK`, `BTC_ZMQ_RAWTX`, `BTC_ZMQ_HASHBLOCK`, `BTC_ZMQ_SEQUENCE` | `tcp://<BTC_RPC_HOST>:28332`–`28335` | ZMQ endpoints for live notifications (`btc.utils.zmq_client`); the node needs matching `zmqpub*` settings |
  | `BTC_RPC_MAX_CONCURRENCY` | `32` | most calls one client sends at once; keep it under the node's limit, 80 by default (`rpcthreads` + `rpcworkqueue`) |

```bash
uv sync                                  # install dependencies
uv run pytest                            # run the tests (the node tests need the node)
uv run python -m btc.tx.fetch <txid> -d  # fetch a transaction and print it decoded
uv run ruff format .                     # format the code, as CI checks
```

What's planned next, phase by phase, is in [ROADMAP.md](ROADMAP.md).

## Directory structure

```
src/btc/
├── ecc/                  elliptic-curve cryptography
│   ├── field_element.py  elements of a prime finite field
│   ├── point.py          points on a curve y² = x³ + ax + b
│   ├── secp256k1.py      Bitcoin's curve, generator G, SEC and address encoding
│   ├── signature.py      ECDSA signatures and DER serialization
│   ├── keys.py           private keys, deterministic signing (RFC 6979), WIF
│   └── constants.py      secp256k1 parameters
├── hash/
│   ├── hashes.py         sha256, double_sha256, hash160
│   ├── base58.py         Base58 and Base58Check
│   └── merkle.py         Merkle trees (not started)
├── script/               Bitcoin Script (see script/README.md and script/TODO.md)
│   ├── script.py         Script, ScriptNum, ScriptError, opcode reading and asm
│   └── constants.py      opcodes and script limits
├── tx/                   transactions
│   ├── transaction.py    data model: Transaction, TxIn, CoinbaseInput, TxOut, Outpoint
│   ├── parser.py         raw bytes to Transaction, legacy and SegWit formats
│   ├── fetch.py          fetch transactions from the node (cached)
│   └── constants.py      sighash types, SegWit marker and flag, coinbase limits
├── block/
│   └── constants.py      difficulty-period and proof-of-work constants
└── utils/
    ├── rpc.py            async JSON-RPC client for Bitcoin Core
    ├── zmq_client.py     async subscriber for the node's ZMQ notifications
    ├── constants.py      integer bounds (INT32_MIN, UINT32_MAX, …)
    ├── encoding.py       little-endian integers and varints (CompactSize)
    ├── cache.py          LRU cache for async functions
    └── log.py            Rich-based logging, log_error helper
tests/                    pytest suite, one file per module, plus live checks against the node
.github/workflows/ci.yml  CI on a self-hosted runner: a formatting check and the tests
```

<sub>*Released under the [MIT License](LICENSE).*</sub>
