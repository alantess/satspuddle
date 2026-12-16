# Script TODO

Roughly in order. The interpreter is the goal: it's what `Transaction.verify_input`
needs. See [README.md](README.md) for what exists.

## Planned

1. [ ] **Interpreter (`eval`)**: see the breakdown below.
2. [x] **`ops()` iterator**: `(opcode, data)` per instruction; `to_asm`,
   `has_valid_ops` and the sigop counters use it.
3. [ ] **`Script.serialize()`**: compactSize length + `raw`. Replaces the
   `encode_varint(script_bytes) + raw` repeated in `TxIn` and `TxOut`.
4. [ ] **`Script.parse(stream)`**: read length + bytes into `Script(raw)`; the
   transaction parser calls it instead of reading scripts itself. Keep the raw bytes.
   Don't copy *Programming Bitcoin*'s cmds-based `parse` (no OP_PUSHDATA4, no
   truncation check, loses the encoding form).

## Unfinished stubs in `script.py`

- [x] `is_p2sh` and `is_p2pkh` properties (`is_pay_to_script_hash` merged into
  `is_p2sh`).

## 1. Interpreter breakdown

Follow Core's `src/script/interpreter.cpp`. Each opcode function takes one execution
context (stack, altstack, condition stack, op count, flags, signature checker) and
raises `ScriptError`. A dict keyed by `OpCode` dispatches to them. `ops.py` is the
natural home.

1. [ ] **Stack basics**: stack and altstack of `bytes`, `cast_to_bool` (`00…00` and
   `00…80` are false), `MAX_STACK_SIZE`, `MAX_SCRIPT_ELEMENT_SIZE`.
2. [ ] **Push and stack ops**: OP_N, OP_1NEGATE, DUP, DROP, SWAP, PICK/ROLL (via
   `ScriptNum.clamp()`), TOALTSTACK/FROMALTSTACK, etc.
3. [ ] **Arithmetic and comparison**: ADD, SUB, 1ADD, NEGATE, ABS, NOT, NUMEQUAL,
   LESSTHAN, MIN/MAX, WITHIN, BOOLAND/BOOLOR, using `ScriptNum`.
4. [ ] **Crypto ops**: RIPEMD160, SHA1, SHA256, HASH160, HASH256.
5. [ ] **Flow control**: IF/NOTIF/ELSE/ENDIF with a condition stack (Core's `vfExec`),
   VERIFY, RETURN. Disabled opcodes (CAT, MUL, …) fail even in unexecuted branches.
6. [ ] **Limits**: 201 non-push ops, 10,000-byte scripts, 1,000 stack + altstack items.
7. [ ] **Signature checks**: CHECKSIG(VERIFY), CHECKMULTISIG(VERIFY) with the extra
   dummy pop, through a signature-checker object (needs sighash, below).
8. [ ] **Timelocks**: CHECKLOCKTIMEVERIFY (BIP 65) and CHECKSEQUENCEVERIFY (BIP 112);
   5-byte ScriptNum operands; compare against the transaction's locktime/sequence.
9. [ ] **`verify_script`**: run script_sig, copy the stack, run script_pubkey, check the
   result; then P2SH (BIP 16: script_sig must be push-only, run the redeem script).
   Never concatenate the two scripts (the 2010 OP_RETURN bug).
10. [ ] **SegWit v0** (BIP 141/143): witness programs, P2WPKH, P2WSH, P2SH-wrapped.
11. [ ] **Taproot** (BIP 341/342): key path, script path, control blocks, annex
    (`ANNEX_TAG`), Tapscript's OP_CHECKSIGADD and the sigop budget
    (`VALIDATION_WEIGHT_*` constants).
12. [ ] **Wire up `Transaction.verify_input`.**

## Needed by the interpreter

- [ ] **Verification flags**: `SCRIPT_VERIFY_P2SH`, `STRICTENC`, `DERSIG`, `LOW_S`,
  `NULLDUMMY`, `MINIMALDATA`, `CLEANSTACK`, `WITNESS`, `TAPROOT`, … as an `IntFlag`.
  Which rules apply depends on block height (soft forks), so they must be optional.
- [ ] **Error codes**: an enum mirroring Core's `ScriptError_t` (`EVAL_FALSE`,
  `OP_COUNT`, `BAD_OPCODE`, `SIG_DER`, …) carried by `ScriptError`, so tests can
  assert the exact reason.
- [ ] **`is_push_only`** (Core's `IsPushOnly`): needed for P2SH spends and SIGPUSHONLY.
- [ ] **Witness program detection** (Core's `IsWitnessProgram`): version byte
  (OP_0, OP_1–OP_16) + one 2–40 byte push → `(version, program)`.
- [ ] **Sighash** (in `btc/tx`, it hashes the transaction):
  - legacy: `FindAndDelete`, OP_CODESEPARATOR, the SIGHASH_SINGLE "return 1" bug;
  - BIP 143 (SegWit v0): hashPrevouts / hashSequence / hashOutputs, input amount;
  - BIP 341 (Taproot): tagged hashes, all spent amounts and scripts.
  - `SIGHASH_ANYONECANPAY` (0x80) and `SIGHASH_DEFAULT` (0x00) are missing from
    `tx/constants.py`.
- [ ] **Signature and key encoding checks**: strict DER (BIP 66), low-S, the hash-type
  byte after the signature, compressed/uncompressed pubkeys. `ecc/signature.py`
  parses DER and `S256Point.verify` checks ECDSA already.
- [ ] **Schnorr** (BIP 340): x-only keys, tagged hashes, verification, for Taproot.

## Worth having

- [ ] **Output type classification** (Core's `Solver` / `TxoutType`): nonstandard,
  pubkey, pubkeyhash, scripthash, multisig, nulldata, witness_v0_keyhash,
  witness_v0_scripthash, witness_v1_taproot, anchor, witness_unknown. Easy live test:
  compare with the node's `scriptPubKey.type`.
- [ ] **More templates**: `p2pk`, `multisig(m, pubkeys)`, `p2wpkh`, `p2wsh`, `p2tr`,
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

- [ ] **Core's test vectors** (`src/test/data/` in bitcoin/bitcoin):
  `script_tests.json` (about 1,200 scripts with flags and expected errors),
  `sighash.json`, `tx_valid.json` / `tx_invalid.json`. The best check of the
  interpreter short of mainnet.
- [ ] **Live end-to-end**: verify every input of the test blocks with
  `prev_outputs()` from the node; every one must pass.
- [ ] **Benchmarks**: interpreter time per input; verifying a full block.
