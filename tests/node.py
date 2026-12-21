"""Helpers for the live tests: calls to the node, failing (never skipping) without it.

Typical usage example:

    from node import node_call, node_rest, node_run

    block = node_call("getblock", node_call("getblockhash", 170), 2)
    raw = node_rest(f"block/{node_call('getblockhash', 170)}.bin")
    entries = node_run(fetch_mempool)  # any async function of an AsyncBitcoinRPC
"""

from collections.abc import Awaitable, Callable
from typing import Any

import anyio
import httpx
import pytest

from satspuddle.utils.rpc import AsyncBitcoinRPC, RPCConfig


def node_call(method: str, *params: Any) -> Any:
    """Call an RPC method on the node (BTC_RPC_* env vars); fail the test if it's unreachable."""
    return node_run(lambda rpc: rpc.call(method, *params))


def node_rest(path: str) -> bytes:
    """GET a REST endpoint on the node, e.g. ``block/<hash>.bin``; fail if it's unreachable."""
    return node_run(lambda rpc: rpc.rest(path))


def node_run(request: Callable[[AsyncBitcoinRPC], Awaitable[Any]]) -> Any:
    """Run request(rpc) on a fresh client; fail the test if the node is unreachable."""
    cfg = RPCConfig.from_env()
    try:
        cfg.auth()
    except (OSError, ValueError) as e:
        pytest.fail(f"no RPC credentials: {e}")

    async def call() -> Any:
        async with AsyncBitcoinRPC(cfg) as rpc:
            return await request(rpc)

    try:
        return anyio.run(call)
    except httpx.ConnectError as e:
        pytest.fail(f"node unreachable at {cfg.url}: {e}")
