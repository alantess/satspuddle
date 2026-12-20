"""Tests for the async RPC client against the live node (BTC_RPC_* env vars).

Never skips: without credentials or a reachable node, it fails.

Typical usage example:

    uv run pytest tests/test_rpc.py
"""

import pickle
import threading
import time

import anyio
import httpx
import pytest

from btc.utils.rpc import AsyncBitcoinRPC, RPCConfig, RPCError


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


def test_client_opens_its_connection_on_first_call(tmp_path):
    cookie = tmp_path / ".cookie"
    cookie.write_text("user:pass")
    rpc = AsyncBitcoinRPC(RPCConfig(cookie_file=cookie))
    assert rpc._client is None  # nothing created yet: may never be needed
    anyio.run(rpc.aclose)  # closing an unused client is fine


def test_client_reads_credentials_up_front(tmp_path):
    with pytest.raises(OSError):
        AsyncBitcoinRPC(RPCConfig(cookie_file=tmp_path / "missing"))


def test_threads_never_create_clients_at_once(tmp_path, monkeypatch):
    # httpx's first client sets up certifi without a lock: concurrent creation can crash.
    cookie = tmp_path / ".cookie"
    cookie.write_text("user:pass")
    inside, most = [0], [0]

    def slow_client(**_: object) -> object:
        inside[0] += 1
        most[0] = max(most[0], inside[0])
        time.sleep(0.002)
        inside[0] -= 1
        return object()

    monkeypatch.setattr(httpx, "AsyncClient", slow_client)
    rpcs = [AsyncBitcoinRPC(RPCConfig(cookie_file=cookie)) for _ in range(16)]
    threads = [threading.Thread(target=rpc._http) for rpc in rpcs]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert most[0] == 1


def test_rpc_error_survives_pickling():
    # Backfill workers are processes: their errors cross back to the parent by pickle.
    error = pickle.loads(pickle.dumps(RPCError(-8, "Block height out of range")))
    assert (error.code, error.message) == (-8, "Block height out of range")
    assert str(error) == "RPC error -8: Block height out of range"
