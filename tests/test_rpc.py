"""Live RPC test against a Bitcoin Core node configured via BTC_RPC_* env vars.

Skips when no credentials or node are available. Set BTC_RPC_REQUIRED=1 (e.g. on
a CI runner that should have a node) to fail instead of skipping.
"""

import os
from typing import NoReturn

import httpx
import pytest

from btc.utils.rpc import AsyncBitcoinRPC, RPCConfig

REQUIRED = os.getenv("BTC_RPC_REQUIRED") == "1"


def _unavailable(reason: str) -> NoReturn:
    if REQUIRED:
        pytest.fail(f"{reason} (BTC_RPC_REQUIRED=1)")
    pytest.skip(reason)


@pytest.mark.anyio
async def test_getblockcount() -> None:
    cfg = RPCConfig.from_env()
    try:
        cfg.auth()
    except (OSError, ValueError) as e:
        _unavailable(f"no RPC credentials: {e}")

    async with AsyncBitcoinRPC(cfg) as rpc:
        try:
            height = await rpc.call("getblockcount")
        except httpx.ConnectError as e:
            _unavailable(f"node unreachable at {cfg.url}: {e}")

    assert isinstance(height, int)
    assert height > 0
