"""Async JSON-RPC and REST client for a Bitcoin Core node.

Authentication uses either an explicit user + password file, or the node's
cookie file when neither is set. REST (``rest``) needs the node started with
``-rest``; it returns raw bytes, far cheaper than JSON for whole blocks.

Environment variables read by ``RPCConfig.from_env``:
    BTC_RPC_HOST           node host (default 127.0.0.1)
    BTC_RPC_PORT           node RPC port (default 8332)
    BTC_RPC_USER           RPC username; requires BTC_RPC_PASSWORD_FILE
    BTC_RPC_PASSWORD_FILE  path to a file holding the RPC password
    BTC_RPC_COOKIE_FILE    path to the node's .cookie (default ~/.bitcoin/.cookie)
    BTC_RPC_MAX_CONCURRENCY  most calls one client sends at once (default 32)

Typical usage example:

    async with AsyncBitcoinRPC(RPCConfig.from_env()) as rpc:
        height = await rpc.call("getblockcount")
        block_hash = await rpc.call("getblockhash", height)
        raw_block = await rpc.rest(f"block/{block_hash}.bin")
"""

import itertools
import os
import threading
from dataclasses import dataclass, field
from pathlib import Path
from time import perf_counter
from typing import Any, Self

import anyio
import httpx

from satspuddle.utils.log import get_logger, log_error

log = get_logger("btc_rpc")

# httpx's first client sets up certifi's CA path without a lock: threads creating clients
# at once (free-threaded Python, one event loop per thread) can crash there.
_client_lock = threading.Lock()

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8332
DEFAULT_COOKIE_FILE = Path("~/.bitcoin/.cookie")
# Most calls one client has in flight. The limit that matters is the node's: by default
# it runs 16 calls at once (rpcthreads) and queues 64 more (rpcworkqueue), and answers
# HTTP 503 past those 80. Measured against our node, throughput levels off from 32.
DEFAULT_MAX_CONCURRENCY = 32


class RPCError(Exception):
    """An error returned by the node in a JSON-RPC response.

    Attributes:
        code: The JSON-RPC error code.
        message: The node's error message.
    """

    def __init__(self, code: int, message: str) -> None:
        super().__init__(f"RPC error {code}: {message}")
        self.code = code
        self.message = message

    def __reduce__(self) -> tuple[type[RPCError], tuple[int, str]]:
        # Pickle rebuilds exceptions from self.args (the formatted text), which doesn't fit
        # __init__; without this, an RPCError in a backfill worker process is lost.
        return type(self), (self.code, self.message)


@dataclass(frozen=True, slots=True)
class RPCConfig:
    """Where the node is and how to authenticate to it.

    Attributes:
        host: The node's host.
        port: The node's RPC port.
        user: RPC user; set with password_file, or neither to use the cookie file.
        password_file: A file holding the RPC password.
        cookie_file: The node's .cookie file.
        max_concurrency: The most calls one client sends at once.
    """

    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    user: str | None = None
    password_file: Path | None = None
    cookie_file: Path = field(default_factory=lambda: DEFAULT_COOKIE_FILE.expanduser())
    max_concurrency: int = DEFAULT_MAX_CONCURRENCY

    def __post_init__(self) -> None:
        if self.max_concurrency < 1:
            raise ValueError(f"max_concurrency must be at least 1, got {self.max_concurrency}")

    @classmethod
    def from_env(cls) -> Self:
        """Build a config from the BTC_RPC_* environment variables."""
        password_file = os.getenv("BTC_RPC_PASSWORD_FILE")
        cookie_file = os.getenv("BTC_RPC_COOKIE_FILE")
        return cls(
            host=os.getenv("BTC_RPC_HOST", DEFAULT_HOST),
            port=int(os.getenv("BTC_RPC_PORT", DEFAULT_PORT)),
            user=os.getenv("BTC_RPC_USER"),
            password_file=Path(password_file).expanduser() if password_file else None,
            cookie_file=Path(cookie_file or DEFAULT_COOKIE_FILE).expanduser(),
            max_concurrency=int(os.getenv("BTC_RPC_MAX_CONCURRENCY", DEFAULT_MAX_CONCURRENCY)),
        )

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def auth(self) -> tuple[str, str]:
        """Return (user, password): from user + password file if set, else the cookie file."""
        if self.user and self.password_file:
            return self.user, self.password_file.read_text().strip()
        if self.user or self.password_file:
            raise ValueError("BTC_RPC_USER and BTC_RPC_PASSWORD_FILE must be set together")
        user, password = self.cookie_file.read_text().strip().split(":", 1)
        return user, password


class AsyncBitcoinRPC:
    """Async JSON-RPC and REST client for one node; use it as an async context manager.

    Attributes:
        cfg: The node's config.
    """

    def __init__(
        self, cfg: RPCConfig, max_concurrency: int | None = None, timeout: float = 30
    ) -> None:
        """Read the credentials now, so bad ones fail early; connect on the first call.

        Args:
            cfg: The node's config.
            max_concurrency: Overrides cfg.max_concurrency for this client.
            timeout: Seconds to wait for each call.
        """
        self.cfg = cfg
        self._auth = cfg.auth()
        self._timeout = timeout
        self._client: httpx.AsyncClient | None = None
        self._limiter = anyio.CapacityLimiter(max_concurrency or cfg.max_concurrency)
        self._ids = itertools.count()

    def _http(self) -> httpx.AsyncClient:
        # Created on first use: ~2.4 ms, wasted when every lookup is cached.
        if self._client is None:
            with _client_lock:
                self._client = httpx.AsyncClient(
                    base_url=self.cfg.url, auth=self._auth, timeout=self._timeout
                )
        return self._client

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def call(self, method: str, *params: Any) -> Any:
        start_time = perf_counter()
        payload = {
            "jsonrpc": "2.0",
            "id": next(self._ids),
            "method": method,
            "params": list(params),
        }
        async with self._limiter:
            r = await self._http().post("/", json=payload)

        if r.status_code == httpx.codes.UNAUTHORIZED:
            log.error("RPC auth failed")
            raise PermissionError("RPC auth failed")

        try:
            body = r.json()
        except ValueError:
            r.raise_for_status()
            raise

        if error := body.get("error"):
            reason = error["message"].partition("\n")[0]  # wrong arguments: a whole help page
            log.error("RPC %s failed: %s (code %s)", method, reason, error["code"])
            raise RPCError(error["code"], error["message"])
        log.debug("%s took %.4fs", method, perf_counter() - start_time)  # not the result: huge
        return body["result"]

    async def rest(self, path: str) -> bytes:
        """GET a REST endpoint and return its body, e.g. ``spenttxouts/<hash>.bin``.

        Args:
            path: The path after ``/rest/``, with its format suffix (.bin, .hex or .json).
        """
        async with self._limiter:
            r = await self._http().get(f"/rest/{path}")
        if r.status_code != httpx.codes.OK:
            message = r.text.strip() or r.reason_phrase
            raise log_error(log, RPCError(r.status_code, f"REST {path}: {message}"))
        return r.content
