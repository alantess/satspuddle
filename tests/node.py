"""Helpers for the live tests: one RPC call to the node, failing (never skipping) without it.

Typical usage example:

    from node import node_call

    block = node_call("getblock", node_call("getblockhash", 170), 2)
"""

from typing import Any

import anyio
import httpx
import pytest

from btc.utils.rpc import AsyncBitcoinRPC, RPCConfig


def node_call(method: str, *params: Any) -> Any:
    """Call an RPC method on the node (BTC_RPC_* env vars); fail the test if it's unreachable."""
    cfg = RPCConfig.from_env()
    try:
        cfg.auth()
    except (OSError, ValueError) as e:
        pytest.fail(f"no RPC credentials: {e}")

    async def call() -> Any:
        async with AsyncBitcoinRPC(cfg) as rpc:
            return await rpc.call(method, *params)

    try:
        return anyio.run(call)
    except httpx.ConnectError as e:
        pytest.fail(f"node unreachable at {cfg.url}: {e}")
