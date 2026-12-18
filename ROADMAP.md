# Roadmap

**Goal:** a decent understanding of how Bitcoin works, built from scratch, ending in a
usable Python API.

**Scope (2026-12-16):** a clean data API over blocks, transactions, fees and the
mempool; see [Next up](#next-up). Data comes from our own Bitcoin Core node over RPC,
REST and ZMQ, and is stored on disk for replay. The node has already validated everything, so further verification work
(SegWit/Taproot signatures, consensus, the UTXO set, wallet) is parked under
[Phases](#phases) as "later".

**Narrowed (2026-12-17):** the data API is the end product. The UTXO set, the wallet
and SegWit/Taproot verification are out of scope, not just later.

**Out of scope:** P2P networking, mining, compact blocks. The node already does the
networking; we'd only need P2P to run without Bitcoin Core.

## Principles

- **The node is the oracle.** Every layer is checked against Bitcoin Core: if our
  answer differs from the node's, ours is wrong. Each phase below lists what to
  compare with.
- **Keep the exact bytes.** Parsed objects serialize back to identical bytes, so
  hashes (txids, block hashes) never drift.
- **Lean data path.** Parsing transactions and blocks imports no verification code;
  verification (`tx/verify.py`) is an optional layer on top. Curve math is delegated
  to OpenSSL (`cryptography`) rather than written in Python.
- **Small, typed, immutable building blocks**, with docstrings that follow the project
  style (module usage block, class attributes, short function docs).

## Where we are

| Area | Status |
|---|---|
| ECC: DER signatures (strict and lax), ECDSA verification via OpenSSL | done (pure-Python curve math and keys removed 2026-12-17) |
| Hashes, Base58Check | done |
| Transactions: model, legacy + SegWit parsing, serialization, txid/wtxid, size/vsize/weight, fee | done, checked against every tx in 3 blocks |
| Fetching from the node: RPC + REST client, cache, concurrent previous-output lookup | done, benchmarked in CI |
| Script: builders, templates, `ops()`, asm, sigop counting, `ScriptNum` | done |
| Blocks | **done for this scope**: parse / serialize, sizes and weight, Merkle check, target and difficulty |
| Fees | **done**: per-tx fees and per-block stats, equal to `getblockstats` |
| Storage | **done**: `DataBuffer` writes blocks, fees and mempool tables as Arrow files; backfill ~40 blocks/s (REST, 8 processes) and resumes (skips stored heights); `compact`; read API `load_range` / `load_blocks` |
| Mempool | **done**: typed entries, per-block stats, a ZMQ `sequence` tracker in exact sync with the node, an exits table (mined or removed) |
| Script interpreter | **paused**: legacy and P2SH spends verify (Core's vectors, real blocks); SegWit and Taproot are out of scope; see [`src/btc/script/TODO.md`](src/btc/script/TODO.md) |
| UTXO set, wallet, SegWit/Taproot verification | out of scope (2026-12-17) |

## Next up

The current scope, in order. Each item is checked against the node.

- [x] **Full block** (`block/block.py`): header + transactions, parse and serialize
  (round-trips `getblock <hash> 0`), weight / vsize, iterate transactions.
  Check against: `getblock` (raw and decoded).
- [x] **Merkle root check** (`hash/merkle.py`): root from the txids, duplicating the
  last hash on odd levels; recomputed root == header's. A cheap proof the block
  parser is right.
- [x] **Difficulty from `bits`**: compact bits ↔ target, difficulty relative to
  `MAX_TARGET`. Check against: `getblockheader` (`difficulty`, `target`).
- [x] **Per-block fee stats** (`block/fees.py`): each transaction's fee and fee rate (spent
  values from REST `spenttxouts`, or `getblock` verbosity 3), block totals and
  weight-weighted fee-rate percentiles. Check against: `getblockstats`.
- [x] **Storage** (`utils/storage.py`): `DataBuffer`, one thread-safe, memory-capped
  buffer for every table; a writer thread batches rows into zstd Arrow IPC files,
  `root/<table>/*.arrow`; `load_table` scans them lazily. Driven by
  `examples/store_blocks.py` (`backfill` over REST with `--jobs` / `--procs`, `follow`
  over ZMQ, `show`).
- [x] **Mempool** (`mempool/`): what's waiting and at what fee rates.
  - [x] `MempoolEntry` (sats, float sat/vB fee rate, entry time and height, Core 31's
    chunk fee rate) and `mempool_stats`: count, vsize, fees, vsize-weighted fee-rate
    percentiles, vbytes above each fee-rate level. Check against: `getmempoolinfo`.
  - [x] `MempoolTracker`: seed from `getrawmempool`, apply ZMQ `sequence` events, one
    update per block: the block, the mempool stats just before it, and every exit
    (`mined` or removed) with its entry and exit times. Re-seeds on ZMQ loss.
    Check against: `getrawmempool false true` (exact txid set).
- [x] **Storage follow-ups**: resume a backfill (skip stored heights); `compact` a
  table's files into one; one fixed schema per table (`mempool_stats`, `mempool_txs`).
- [x] **Read API**: `load_range` (a height range, newest row per key) and
  `load_blocks` (blocks + fees + mempool stats joined, one row per block).
- [x] **Tests** for storage, the read API and the mempool tracker.

**Dropped from this scope** (verification only, the node already does it): BIP 143
and BIP 341 sighashes, BIP 340 Schnorr, the BIP 141 witness commitment, BIP 34
coinbase height, chainwork and retargeting. They stay in the phases below.

## Phases

**Later**: the full plan, kept for reference; outside the current scope except where
[Next up](#next-up) pulls an item in. Phases 5 (UTXO set) and 8 (wallet) and the
SegWit/Taproot parts of 1 and 2 are out of scope (2026-12-17). The order follows the
dependencies:

```
1 script interpreter ─┬─► 4 consensus ─► 5 UTXO set ─┬─► 6 ZMQ live feed
2 sighash + Schnorr ──┤                              ├─► 7 mempool + relay policy
3 blocks + merkle ────┘                              └─► 8 wallet (also needs 2)
                                                         9 API (throughout)
```

Phases 1–3 are independent of each other and can be done in any order.

### 1. Script interpreter

Run scripts the way Core's `interpreter.cpp` does: the stack machine, every opcode,
limits, flags, P2SH, SegWit v0 and Taproot, ending in `tx.verify.verify_input`.
The full checklist is in [`src/btc/script/TODO.md`](src/btc/script/TODO.md).

**Check against:** Core's `script_tests.json` / `tx_valid.json` / `tx_invalid.json`,
and every input of real mainnet blocks (all must pass).

### 2. Signature hashes and Schnorr

What a signature actually signs. Needed by both the interpreter and the wallet.

- [x] **Legacy sighash**: the script code, `FindAndDelete`, OP_CODESEPARATOR, and the
  SIGHASH_SINGLE bug that signs the number 1 (`tx/sighash.py`, Core's `sighash.json`).
- [ ] **BIP 143** (SegWit v0): hashPrevouts, hashSequence, hashOutputs, the amount spent.
- [ ] **BIP 341** (Taproot): tagged hashes, every spent amount and script, annex,
  extension for script paths (BIP 342).
- [ ] Sighash flags: `ALL`, `NONE`, `SINGLE`, `ANYONECANPAY`; `DEFAULT` for Taproot,
  still missing from `tx/constants.py`.
- [ ] **Schnorr signatures (BIP 340)**: x-only public keys, tagged hashes, sign and
  verify.
- [x] **Encoding rules**: strict DER (BIP 66), low-S, public key formats (`script/sigencoding.py`).
- [x] **Fast path**: ECDSA verification through OpenSSL (`ecc/ecdsa.py`, ~0.2 ms per
  signature). coincurve (libsecp256k1) has no Python 3.14 build yet; Schnorr would
  need it or OpenSSL support.

**Check against:** `sighash.json` and BIP 340/341 test vectors; real signatures in
mainnet transactions must verify.

### 3. Blocks, Merkle trees, proof of work

- [x] **Block header** (`block/block.py`): 80 bytes (version, previous hash, Merkle
  root, time, bits, nonce), serialize/deserialize, block hash; round-trips the node's
  headers from genesis to the tip.
- [ ] **Merkle tree** (`hash/merkle.py`): root from the txids, duplicating the last
  hash on odd levels; watch for the duplicate-transaction bug (CVE-2012-2459). Merkle
  proofs for a single transaction.
- [x] **Full block**: header + transactions, parsing and serialization, block weight.
- [ ] **Witness commitment** (BIP 141): the wtxid Merkle root in a coinbase OP_RETURN.
- [ ] **Proof of work**: `bits` ↔ target, hash below target, chainwork, difficulty
  retargeting every 2,016 blocks (`MAX_TARGET`, `TWO_WEEKS` in `block/constants.py`).
- [ ] **BIP 34**: the block height at the start of the coinbase, as a `ScriptNum`.

**Check against:** `getblockheader`, `getblock` (raw and decoded), `getblockstats`.

### 4. Consensus validation

The rules that need context beyond a single transaction.

- [ ] **Transaction checks**: no duplicate inputs, amounts within `MAX_MONEY`,
  locktime and sequence finality (BIP 68, BIP 113 median time past), coinbase outputs
  spendable only after 100 blocks.
- [ ] **Block checks**: subsidy halving every 210,000 blocks, coinbase claims at most
  subsidy + fees, weight and sigop-cost limits, timestamp rules, witness commitment.
- [ ] **Soft fork heights**: which script flags apply from which block (P2SH, BIP 34,
  BIP 66, CLTV, CSV, SegWit, Taproot). Our test blocks 481,824 and 709,632 are the
  SegWit and Taproot activation blocks.
- [ ] **Chain selection**: header chain, most total work wins, reorgs.

**Check against:** `getblockchaininfo`, `getdeploymentinfo`; every block we validate
must be accepted, and Core's `tx_invalid` / block test cases must be rejected for the
same reason.

### 5. UTXO set

Every unspent output: what makes validation independent of the node.

- [ ] **Coin**: value, script, height, is-coinbase.
- [ ] **Storage**: SQLite (or LMDB); about 180M coins on mainnet.
- [ ] **Connect / disconnect blocks**: spend inputs, add outputs, keep undo data so a
  block can be rolled back in a reorg.
- [ ] **Start from a snapshot**: replaying ~900k blocks in Python would take days to
  weeks. Load the node's `dumptxoutset` instead and validate onwards from its height.
  Its format uses Core's compressed amounts and scripts (`CompressAmount`,
  `CompressScript`), worth implementing for their own sake.
- [ ] Replace `fetch.prev_outputs()`'s node lookups with UTXO lookups.

**Check against:** `gettxout` for single coins, `gettxoutsetinfo` (coin count, total
amount, set hash) for the whole set.

### 6. ZMQ live feed

New blocks and transactions pushed by the node as they arrive, instead of polling.

- [x] **Node config**: `zmqpubrawblock`, `zmqpubrawtx`, `zmqpubhashblock`,
  `zmqpubsequence`. The node is on another machine, so the endpoints must bind to an
  address this machine can reach (not 127.0.0.1), and the ports must be open.
- [x] **Async subscriber** (`pyzmq`, fits the existing anyio code): parse each message
  with our own parsers; detect missed messages by their sequence numbers.
- [ ] **Pipeline**: new block → validate → connect to the UTXO set. The `sequence`
  topic reports block connects and disconnects (reorgs) and mempool adds and removes.
- [ ] Catch up over RPC after a restart or a gap.

**Check against:** the node's tip (`getbestblockhash`) and mempool after each event.

### 7. Mempool and relay policy

What the node accepts and relays, beyond what consensus allows.

- [ ] **Our mempool**: seeded from `getrawmempool`, kept current by ZMQ `sequence`
  events; parent/child links between unconfirmed transactions.
- [ ] **Standardness**: standard output types, script_sig size and push-only, dust,
  OP_RETURN limits (changed in Core 30), transaction weight.
- [ ] **Fees**: fee rate per vbyte, minimum relay fee (read the node's own settings
  from `getmempoolinfo`), ancestor/descendant packages.
- [ ] **Replacement**: RBF rules (full RBF is Core's default), TRUC (v3) transactions,
  pay-to-anchor outputs.

**Check against:** `testmempoolaccept`. The node says whether it would accept a
transaction and why not, so every verdict, including the rejection reason, can be
compared with ours.

### 8. Wallet

- [ ] **Addresses**: Bech32 (BIP 173) and Bech32m (BIP 350) for SegWit and Taproot;
  script ↔ address for every output type.
- [ ] **HD keys**: BIP 32 derivation, BIP 39 mnemonics, paths BIP 44 / 84 / 86.
- [ ] **Finding our coins**: scan the UTXO set for our scripts.
- [ ] **Building transactions**: coin selection, change, fee rate (`estimatesmartfee`),
  RBF signalling.
- [ ] **Signing**: P2PKH, P2WPKH, P2TR key path, using phase 2's sighashes.
- [ ] **PSBT** (BIP 174/370): optional, for working with other wallets.
- [ ] **Broadcasting**: `testmempoolaccept`, then `sendrawtransaction`.

**Test on regtest or signet, never with mainnet coins.** The node is mainnet, so the
wallet needs a second `bitcoind -regtest` (it can run in CI and mine blocks on demand).

**Check against:** `deriveaddresses` and `getdescriptorinfo` for keys and addresses,
`scantxoutset` for finding coins, BIP 32/39/84/86 test vectors.

### 9. The API (throughout)

The usable end product. Decide it as the pieces land, not at the end.

- [ ] **Public surface**: what users import (`btc.Transaction`, `btc.Block`,
  `btc.Script`, …), with everything else private.
- [ ] **A `Node` facade**: one object over RPC + ZMQ + caching, e.g. `node.block(height)`,
  `node.transaction(txid)`, `async for block in node.new_blocks()`.
- [ ] **Validation entry points**: `validate_transaction(tx)`, `validate_block(block)`
  returning a result with a reason, not just a bool.
- [ ] **Errors**: one exception hierarchy, with Core-style reason codes.
- [ ] **Docs**: usage examples in module docstrings; this file and the READMEs kept current.
- [ ] Optional: a small CLI (`btc tx <txid>`, `btc verify <txid>`).

## Cross-cutting

- **Testing**: unit tests per module; live checks against the node that never skip;
  Core's JSON test vectors where they exist.
- **Benchmarks**: track the hot paths in CI (parsing, signature checks, block
  validation, UTXO lookups), as already done for fetching.
- **Performance**: signature checks run in OpenSSL; batch database writes where it
  matters.
