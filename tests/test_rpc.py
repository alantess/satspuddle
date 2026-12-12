"""Live RPC test against a Bitcoin Core node configured via BTC_RPC_* env vars.

Never skips: without credentials or a reachable node, it fails.
"""

import httpx
import pytest

from btc.utils.rpc import AsyncBitcoinRPC, RPCConfig


@pytest.mark.anyio
async def test_getblockcount() -> None:
    cfg = RPCConfig.from_env()
    try:
        cfg.auth()
    except (OSError, ValueError) as e:
        pytest.fail(f"no RPC credentials: {e}")

    async with AsyncBitcoinRPC(cfg) as rpc:
        try:
            height = await rpc.call("getblockcount")
        except httpx.ConnectError as e:
            pytest.fail(f"node unreachable at {cfg.url}: {e}")

    assert isinstance(height, int)
    assert height > 0
