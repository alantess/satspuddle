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


# --- configuration (no node needed) --------------------------------------------


def test_max_concurrency_defaults_to_32(monkeypatch):
    monkeypatch.delenv("BTC_RPC_MAX_CONCURRENCY", raising=False)
    assert RPCConfig.from_env().max_concurrency == 32


def test_max_concurrency_from_env(monkeypatch):
    monkeypatch.setenv("BTC_RPC_MAX_CONCURRENCY", "8")
    assert RPCConfig.from_env().max_concurrency == 8


@pytest.mark.parametrize("value", ["0", "-1"])
def test_max_concurrency_must_be_positive(monkeypatch, value):
    monkeypatch.setenv("BTC_RPC_MAX_CONCURRENCY", value)
    with pytest.raises(ValueError, match="at least 1"):
        RPCConfig.from_env()


def test_client_uses_config_concurrency_unless_overridden(tmp_path):
    cookie = tmp_path / ".cookie"
    cookie.write_text("user:pass")
    cfg = RPCConfig(cookie_file=cookie, max_concurrency=5)
    assert AsyncBitcoinRPC(cfg)._limiter.total_tokens == 5
    assert AsyncBitcoinRPC(cfg, max_concurrency=12)._limiter.total_tokens == 12
