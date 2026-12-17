# Script TODO

Roughly in order. The interpreter is the goal: it's what `tx.verify.verify_input`
needs. See [README.md](README.md) for what exists.

**Paused (2026-12-16):** legacy and P2SH verification is done and enough for the
current scope (a data API; see [ROADMAP.md](../../../ROADMAP.md#next-up)). SegWit,
Taproot and the rest below are later.

## Planned

1. [ ] **Interpreter**: legacy and P2SH spends verify; SegWit and Taproot are later (see
   the breakdown below).
2. [x] **`ops()` iterator**: `(opcode, data)` per instruction; `to_asm`,
   `has_valid_ops` and the sigop counters use it.
3. [x] **`Script.serialize()`**: compactSize length + `raw`. Replaces the
   `encode_varint(script_bytes) + raw` repeated in `TxIn` and `TxOut`.
4. [x] **`Script.parse(stream)`**: read length + bytes into `Script(raw)`; the
   transaction parser calls it instead of reading scripts itself. Keep the raw bytes.
   Don't copy *Programming Bitcoin*'s cmds-based `parse` (no OP_PUSHDATA4, no
   truncation check, loses the encoding form).

## Unfinished stubs in `script.py`

- [x] `is_p2sh` and `is_p2pkh` properties (`is_pay_to_script_hash` merged into
  `is_p2sh`).
- [x] `p2ms`, `is_push_only`, `is_pay_to_anchor`, `is_taproot`,
  `is_pay_to_witness_script_hash`, `witness_program`.

## 1. Interpreter breakdown

Follows Core's `src/script/interpreter.cpp`: `interpreter.py` has the loop and limits,
`ops.py` one handler per opcode taking an `ExecContext`, dispatched by `OP_HANDLERS`.
Steps 1-9 and 12 pass Core's vectors (see README.md).

1. [x] **Stack basics**: stack and altstack of `bytes`, `cast_to_bool` (`00…00` and
   `00…80` are false), `MAX_STACK_SIZE`, `MAX_SCRIPT_ELEMENT_SIZE`.
2. [x] **Push and stack ops**: OP_N, OP_1NEGATE, DUP, DROP, SWAP, PICK/ROLL (via
   `ScriptNum.clamp()`), TOALTSTACK/FROMALTSTACK, etc.
3. [x] **Arithmetic and comparison**: ADD, SUB, 1ADD, NEGATE, ABS, NOT, NUMEQUAL,
   LESSTHAN, MIN/MAX, WITHIN, BOOLAND/BOOLOR, using `ScriptNum`.
4. [x] **Crypto ops**: RIPEMD160, SHA1, SHA256, HASH160, HASH256.
5. [x] **Flow control**: IF/NOTIF/ELSE/ENDIF with a condition stack (Core's `vfExec`),
   VERIFY, RETURN. Disabled opcodes (CAT, MUL, …) fail even in unexecuted branches.
6. [x] **Limits**: 201 non-push ops, 10,000-byte scripts, 1,000 stack + altstack items.
7. [x] **Signature checks**: CHECKSIG(VERIFY), CHECKMULTISIG(VERIFY) with the extra
   dummy pop (NULLDUMMY) and NULLFAIL, through a `SignatureChecker` (`checker.py`;
   `btc/tx/checker.py` for a real transaction). Legacy scripts cut the signature out of
   the script code (`Script.find_and_delete`).
8. [x] **Timelocks**: CHECKLOCKTIMEVERIFY (BIP 65) and CHECKSEQUENCEVERIFY (BIP 112),
   5-byte operands, compared by the checker with the lock time and sequence (BIP 68).
9. [x] **`verify_script`**: script_sig then script_pubkey on one stack, then P2SH (BIP
   16), CLEANSTACK, and the witness malleability checks. Witness programs go to
   `_verify_witness_program`, which raises NotImplementedError for now.
10. [ ] **SegWit v0** (BIP 141/143): fill in `_verify_witness_program` for version 0
    (P2WPKH runs an implied P2PKH script; P2WSH checks the script's SHA-256, then runs
    it with `SigVersion.WITNESS_V0`, 520-byte item limit, implied CLEANSTACK), plus the
    BIP 143 sighash in the checker (it raises NotImplementedError for `WITNESS_V0`).
    The vector harness then drops its `_needs_segwit` filter for these.
11. [ ] **Taproot** (BIP 341/342): key path, script path, control blocks, annex
    (`ANNEX_TAG`), Tapscript's OP_CHECKSIGADD and the sigop budget
    (`VALIDATION_WEIGHT_*` constants).
12. [x] **Wire up `verify_input`**: runs `verify_script` with a
    `TransactionSignatureChecker`; `MANDATORY_FLAGS` by default.

## Needed by the interpreter

- [x] **Verification flags**: `ScriptFlags` in `flags.py`.
- [ ] **Flags per block height**: which soft-fork flags apply from which height
  (Core's `GetBlockScriptFlags`); belongs with block validation. The live test has a
  copy. `MANDATORY_FLAGS` (all soft forks) and `STANDARD_FLAGS` (policy) are in
  `flags.py`.
- [x] **Error codes**: `ScriptErrorCode` in `errors.py`; the vector test asserts them.
- [x] **`is_push_only`** (Core's `IsPushOnly`): needed for P2SH spends and SIGPUSHONLY.
- [x] **Witness program detection**: `Script.witness_program`.
- [ ] **Sighash** (`btc/tx/sighash.py`):
  - [x] legacy (`legacy_sighash`): OP_CODESEPARATOR removal, the SIGHASH_SINGLE
    "return 1" bug; all 500 of Core's `sighash.json` vectors pass;
  - [ ] BIP 143 (SegWit v0): hashPrevouts / hashSequence / hashOutputs, input amount;
  - [ ] BIP 341 (Taproot): tagged hashes, all spent amounts and scripts, and
    `SIGHASH_DEFAULT` (0x00) in `tx/constants.py`.
- [x] **Signature and key encoding checks** (`sigencoding.py`): strict DER (BIP 66),
  low-S, defined hash types, compressed/uncompressed keys. Verification parses DER
  leniently (`Signature.parse_lax`), as Core does, for signatures from before BIP 66.
- [ ] **Schnorr** (BIP 340): x-only keys, tagged hashes, verification, for Taproot.

## Worth having

- [ ] **Output type classification** (Core's `Solver` / `TxoutType`): nonstandard,
  pubkey, pubkeyhash, scripthash, multisig, nulldata, witness_v0_keyhash,
  witness_v0_scripthash, witness_v1_taproot, anchor, witness_unknown. Easy live test:
  compare with the node's `scriptPubKey.type`.
- [ ] **More templates** (`p2ms`, `p2wpkh`, `p2wsh`, `p2tr` done): `p2pk`,
  `null_data` (OP_RETURN), and the matching script_sig/witness builders.
- [ ] **Addresses**: script ↔ address. Base58Check for P2PKH/P2SH (`hash/base58.py`
  exists); Bech32/Bech32m for SegWit/Taproot (not written yet).
- [ ] **Public legacy sigop count**: make `_count_sig_ops(accurate=False)` public, plus
  witness sigops, for the block limit (`MAX_BLOCK_SIGOPS_COST`).
- [ ] **BIP 34 coinbase height**: first push of a coinbase script as a `ScriptNum`.
  First real use of `ScriptNum`; live-testable against block heights.
- [ ] **Readable scripts in transactions**: `TxIn`/`TxOut` reprs still print script hex;
  switch to `to_asm()`.
- [ ] **Builder that doesn't copy**: each `push_*` copies the bytes. Fine at script
  sizes; a builder that collects parts and joins once would avoid it if it shows up in
  benchmarks.

## Testing

- [ ] **Core's test vectors** (`src/test/data/` in bitcoin/bitcoin, in `tests/data/`):
  1,117 of the 1,222 `script_tests.json` vectors run (the rest need SegWit or
  Taproot); all of `sighash.json`. Still to add: `tx_valid.json` / `tx_invalid.json`
  (whole transactions, several inputs, per-test flags).
- [ ] **Live end-to-end**: legacy inputs of real blocks verify (`tests/test_verify.py`);
  SegWit and Taproot inputs once those are written.
- [x] **Faster ECDSA**: verification runs in OpenSSL (`ecc/ecdsa.py`), ~0.2 ms per
  signature instead of ~13 ms in pure Python.
- [ ] **Benchmarks**: interpreter time per input; verifying a full block.
