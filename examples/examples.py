"""Examples: transactions, scripts and blocks from the node, over ZMQ and RPC.

ZMQ pushes new transactions and blocks as they happen; RPC looks up any past one. Both
read the node's settings from the BTC_RPC_* / BTC_ZMQ_* env vars.

    ZMQ (live):
      mempool       parse new mempool transactions and name their output scripts
      verify        verify the legacy (non-witness) inputs of new transactions
      blocks        decode the header of each new block (one every ~10 minutes)
    RPC (lookup):
      tx TXID       a transaction's scripts, fee, and its legacy inputs verified
      block HEIGHT  a block's header, checked against the node's hash

Typical usage example:

    uv run python examples/examples.py mempool --count 5
    uv run python examples/examples.py tx 452c629d67e41baec3ac6f04fe744b4b9617f8f859c63b3002f8684e7a4fee03
    uv run python examples/examples.py block 170
"""

import argparse

import anyio

from btc.block.block import BlockHeader
from btc.block.constants import HEADER_SIZE
from btc.script.script import Script
from btc.tx.fetch import get_parsed_transaction, prev_outputs
from btc.tx.parser import parse_transaction
from btc.tx.transaction import Transaction, TxOut
from btc.tx.verify import verify_input
from btc.utils.rpc import AsyncBitcoinRPC, RPCConfig
from btc.utils.zmq_client import Topic, ZMQConfig, ZMQSubscriber


def script_type(script: Script) -> str:
    """A short name for a script_pubkey's template."""
    if script.is_p2pkh:
        return "p2pkh"
    if script.is_p2sh:
        return "p2sh"
    if script.is_unspendable:
        return "op_return"
    match script.witness_program:
        case (0, program) if len(program) == 20:
            return "p2wpkh"
        case (0, program) if len(program) == 32:
            return "p2wsh"
        case (1, program) if len(program) == 32:
            return "p2tr"
        case (version, _):
            return f"witness_v{version}"
    return "other"


def print_verified_inputs(tx: Transaction, spent: list[TxOut]) -> None:
    """Verify each legacy input; SegWit and Taproot verification isn't written yet."""
    for i, (tx_in, prev_output) in enumerate(zip(tx.inputs, spent, strict=True)):
        kind = script_type(prev_output.script_pubkey)
        result = (
            "skipped (witness)"
            if tx_in.witness
            else ("valid" if verify_input(tx, i, prev_output) else "INVALID")
        )
        print(f"  input {i}: {prev_output.value:>12} sat  {kind:10} {result}")


# --- ZMQ: live -----------------------------------------------------------------------


async def watch_mempool(count: int) -> None:
    """Print each new mempool transaction: its size, inputs and output script types."""
    async with ZMQSubscriber(ZMQConfig.from_env(), [Topic.RAWTX]) as sub:
        for _ in range(count):
            tx = parse_transaction((await sub.recv()).body.hex())
            outputs = ", ".join(f"{o.value} sat {script_type(o.script_pubkey)}" for o in tx.outputs)
            print(f"{tx.id()}  {tx.vsize()} vB  {tx.tx_in_count} in  ->  {outputs}")


async def verify_new_transactions(count: int) -> None:
    """Verify the inputs of new mempool transactions that have a legacy input."""
    async with ZMQSubscriber(ZMQConfig.from_env(), [Topic.RAWTX]) as sub:
        checked = 0
        while checked < count:
            tx = parse_transaction((await sub.recv()).body.hex())
            if tx.is_coinbase or all(tx_in.witness for tx_in in tx.inputs):
                continue
            print(tx.id())
            print_verified_inputs(tx, await prev_outputs(tx))  # spent outputs: over RPC
            checked += 1


async def watch_blocks(count: int) -> None:
    """Print the header of each new block: its hash, parent, time and target bits."""
    async with ZMQSubscriber(ZMQConfig.from_env(), [Topic.RAWBLOCK]) as sub:
        for _ in range(count):
            block = (await sub.recv()).body
            print(BlockHeader.deserialize(block[:HEADER_SIZE]), f"({len(block):,} bytes)")


# --- RPC: lookup ---------------------------------------------------------------------


async def show_transaction(txid: str) -> None:
    """Print a transaction's scripts and fee, and verify its legacy inputs."""
    tx = await get_parsed_transaction(txid)
    spent = await prev_outputs(tx)
    fee = tx.fee([prev_output.value for prev_output in spent])
    print(f"{tx.id()}  {tx.vsize()} vB  fee {fee} sat ({fee / tx.vsize():.1f} sat/vB)")
    for i, tx_out in enumerate(tx.outputs):
        print(f"  output {i}: {tx_out.value:>11} sat  {tx_out.script_pubkey.to_asm()}")
    print_verified_inputs(tx, spent)


async def show_block(height: int) -> None:
    """Print the header of the block at height, checking our hash against the node's."""
    async with AsyncBitcoinRPC(RPCConfig.from_env()) as rpc:
        block_hash = await rpc.call("getblockhash", height)
        raw = bytes.fromhex(await rpc.call("getblockheader", block_hash, False))  # False: hex
    header = BlockHeader.deserialize(raw)
    print(header)
    print("hash matches the node" if header.id() == block_hash else "HASH MISMATCH")


def main() -> None:
    parser = argparse.ArgumentParser(description="Transactions, scripts and blocks, live.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, about in (
        ("mempool", "ZMQ: new mempool transactions"),
        ("verify", "ZMQ: verify new transactions"),
        ("blocks", "ZMQ: new block headers"),
    ):
        command = commands.add_parser(name, help=about)
        command.add_argument("--count", type=int, default=5, help="messages to handle")
    commands.add_parser("tx", help="RPC: one transaction").add_argument("txid")
    commands.add_parser("block", help="RPC: one block header").add_argument("height", type=int)

    args = parser.parse_args()
    match args.command:
        case "mempool":
            anyio.run(watch_mempool, args.count)
        case "verify":
            anyio.run(verify_new_transactions, args.count)
        case "blocks":
            anyio.run(watch_blocks, args.count)
        case "tx":
            anyio.run(show_transaction, args.txid)
        case "block":
            anyio.run(show_block, args.height)


if __name__ == "__main__":
    main()
