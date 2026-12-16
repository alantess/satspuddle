# `btc.script`

Bitcoin Script: the small stack language that locks every output and unlocks every
input. Modeled on Bitcoin Core's `src/script/script.h` / `script.cpp`; names map to
Core's where they can (`GetScriptOp` → `get_script_op`, `CScriptNum` → `ScriptNum`).

What's left to build is in [TODO.md](TODO.md).

## Files

| File | Contents |
|---|---|
| `constants.py` | Consensus limits (`MAX_SCRIPT_SIZE`, `MAX_OPS_PER_SCRIPT`, …), the `OpCode` enum (all of Core's, with aliases such as `OP_TRUE`, `OP_NOP2`), `MAX_OPCODE`, and the ScriptNum encoding constants |
| `script.py` | `Script`, `ScriptNum`, `ScriptError`, `get_op_name`, `get_script_op` |

Shared integer bounds (`INT32_MIN`, `UINT32_MAX`, …) live in `btc/utils/constants.py`.

## Design

- **A script is its exact bytes.** `Script.raw` is never rebuilt from parsed opcodes:
  a push can be written in more than one form (e.g. `OP_PUSHDATA1` for 5 bytes), and
  re-encoding it would change the transaction's txid. Instructions are read from the
  bytes when needed (`ops()`).
- **Immutable.** `Script` and `ScriptNum` are frozen dataclasses. Builders (`push_*`,
  `p2sh`, …) return a new `Script` instead of changing one in place.
- **Opcodes are ints.** `ops()` and `get_op()` return the opcode as a plain `int`:
  direct pushes (0x01–0x4b) and undefined bytes have no `OpCode` member. Compare with
  `OpCode` members as usual (`opcode == OpCode.OP_DUP`).
- **Errors raise.** Malformed scripts raise `ScriptError` instead of returning `False`,
  so callers learn why. Functions that Core defines as lenient (sigop counting,
  `has_valid_ops`, `to_asm`) catch it and behave as Core does.

## API

### `Script`

| Group | Members |
|---|---|
| Create | `Script(raw)` (bytes, bytearray or memoryview), `Script()` (empty) |
| Build | `push_opcode(op)`, `push_data(data)`, `push_int(n)` |
| Templates | `Script.p2pkh(pubkey_hash)`, `Script.p2sh(redeem_script)` |
| Read | `ops()` → `(opcode, data)` per instruction; `get_op(pc)` → `(opcode, data, next_pc)` or `None` |
| Inspect | `is_p2sh`, `is_p2pkh`, `has_valid_ops`, `is_unspendable`, `get_sig_op_count(script_sig)` |
| Small numbers | `Script.decode_op_n(opcode)`, `Script.encode_op_n(n)` (OP_0, OP_1–OP_16 ↔ 0–16) |
| Display | `to_asm()` (the node's `asm` format), `repr()` → `Script(OP_DUP OP_HASH160 … OP_CHECKSIG)` |

```python
from btc.hash.hashes import hash160
from btc.script.constants import OpCode
from btc.script.script import Script

redeem = (
    Script()
    .push_int(2)
    .push_data(pk1)
    .push_data(pk2)
    .push_data(pk3)
    .push_int(3)
    .push_opcode(OpCode.OP_CHECKMULTISIG)
)
locking = Script.p2sh(redeem)  # Script(OP_HASH160 <20 bytes> OP_EQUAL)
unlocking = Script().push_int(0).push_data(sig1).push_data(sig2).push_data(redeem.raw)

locking.get_sig_op_count(unlocking)  # 2-of-3 multisig: 3
```

Which builder to use:

| Piece | Bytes | Method |
|---|---|---|
| an instruction (OP_DUP, OP_EQUAL, …) | 1 | `push_opcode` |
| data (hash, pubkey, signature, redeem script) | size prefix + bytes as is | `push_data` |
| a number (key count, locktime, height) | OP_N, or size prefix + ScriptNum bytes | `push_int` |

### `ScriptNum`

The interpreter's number type (Core's `CScriptNum`): little-endian, sign in the top bit
of the last byte, shortest form.

- `ScriptNum.from_bytes(encoded, required_minimal, max_bytes=4)` reads a stack item. Arithmetic
  inputs are limited to 4 bytes; CLTV/CSV use 5. `required_minimal` rejects padding
  (`01 00`) and negative zero (`80`).
- `to_bytes()` writes the shortest encoding; `clamp()` is Core's `getint()` (int32).
- Operators: comparisons, `+`, `-`, unary `-`, `&`, with a `ScriptNum` or an `int` on
  either side. Results outside int64 raise `OverflowError` (Core asserts).
- `bool(ScriptNum(0))` is `False`; `hash(ScriptNum(n)) == hash(n)`.

## Verified against the node

- `to_asm()` matches the node's `asm` for all 11,581 output scripts in blocks 170,
  481,824 and 709,632.
- `Script.p2pkh(h)` rebuilds all 3,409 P2PKH outputs in block 481,824 byte for byte.

Unit tests: `tests/test_script.py`, `tests/test_script_num.py`.
