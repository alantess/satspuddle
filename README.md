# btcv2_impl

A from-scratch implementation of Bitcoin in Python: transaction and block parsing, Bitcoin's
hashes and encodings, and a script interpreter that verifies legacy and P2SH spends (ECDSA
via OpenSSL).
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
└── utils/
    ├── rpc.py            async JSON-RPC and REST client for Bitcoin Core
    ├── zmq_client.py     async subscriber for the node's ZMQ notifications
    ├── storage.py        DataBuffer: thread-safe buffer writing tables as Arrow files
    ├── constants.py      integer bounds (INT32_MIN, UINT32_MAX, …), HASH_SIZE, COIN
    ├── helpers.py        shared checks and reads: check_range, check_size, read_exact
    ├── encoding.py       little-endian integers and varints (CompactSize)
    ├── cache.py          LRU cache for async functions
    └── log.py            Rich-based logging, log_error helper
examples/                 examples.py (ZMQ + RPC lookups), store_blocks.py (backfill / follow to disk)
tests/                    pytest suite, one file per module, plus live checks against the node
.github/workflows/ci.yml  CI on a self-hosted runner: a formatting check and the tests
```

<sub>*Released under the [MIT License](LICENSE).*</sub>
