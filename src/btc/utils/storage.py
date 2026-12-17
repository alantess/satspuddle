"""Buffer rows in memory and write them to disk as Arrow IPC (Feather v2) files, one folder per table.

Producers (block or mempool fetchers) ``put`` rows on any thread; a writer thread runs
``run(root)``, batching each table's rows into ``root/<table>/<time_ns>-<id>.arrow`` files.
Memory use is capped: ``put`` blocks while the buffer is full. A row is a dataclass (``TxFee``,
``BlockFeeStats``, a mempool entry), a mapping (RPC JSON), or a type with a converter in
``ROW_CONVERTERS`` (``Block``); keyword columns such as ``height`` are added to every row.

Typical usage example:

    with DataBuffer() as buffer:
        writer = threading.Thread(target=buffer.run, args=(root,))
        writer.start()
        buffer.put(Table.BLOCKS, [block], height=height)
        buffer.put(Table.TX_FEES, fees, height=height)
        buffer.put(Table.BLOCK_FEES, [stats])
    writer.join()  # closing lets the writer finish the last chunks
    load_table(root, Table.TX_FEES).filter(pl.col("height") == height).collect()
"""

import dataclasses
import sys
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from enum import StrEnum
from pathlib import Path
from typing import Any, Self
from uuid import uuid4

import polars as pl
import psutil

from btc.block.block import Block
from btc.utils.encoding import hash_to_hex
from btc.utils.log import get_logger, log_error

__all__ = ["ROW_CONVERTERS", "BufferClosed", "DataBuffer", "Table", "load", "load_table"]

log = get_logger("storage")

_GIB = 1024**3
_COMPRESSION = "zstd"
_SUFFIX = ".arrow"


class Table(StrEnum):
    """The tables we store; each is a folder of Arrow files under the root."""

    BLOCKS = "blocks"
    BLOCK_FEES = "block_fees"
    TX_FEES = "tx_fees"
    MEMPOOL = "mempool"


class BufferClosed(Exception):
    """put() on a closed buffer, or get() on one that is closed and empty."""


def _block_row(block: Block) -> dict[str, Any]:
    header = block.header
    size, base_size = block.size(), block.base_size()
    return {
        "hash": block.id(),
        "prev_hash": hash_to_hex(header.hash_prev_block),
        "merkle_root": hash_to_hex(header.hash_merkle_root),
        "version": header.version,
        "time": header.time,
        "bits": header.bits,
        "nonce": header.nonce,
        "difficulty": header.difficulty,
        "tx_count": block.tx_count,
        "size": size,
        "base_size": base_size,
        "weight": base_size * 3 + size,  # BIP 141; saves re-serializing for block.weight()
    }


ROW_CONVERTERS: dict[type, Callable[[Any], dict[str, Any]]] = {Block: _block_row}
"""Flatten a type that isn't a dataclass or mapping into one row; add new types here."""


def _to_row(row: Any) -> dict[str, Any]:
    if (convert := ROW_CONVERTERS.get(type(row))) is not None:
        return convert(row)
    if dataclasses.is_dataclass(row) and not isinstance(row, type):
        return {f.name: getattr(row, f.name) for f in dataclasses.fields(row)}
    if isinstance(row, Mapping):
        return dict(row)
    raise log_error(log, TypeError(f"no row converter for {type(row).__name__}"))


def _to_frame(rows: Sequence[Any], columns: Mapping[str, Any]) -> pl.DataFrame:
    """One row per item, with the keyword columns first."""
    return pl.DataFrame([{**columns, **_to_row(row)} for row in rows], infer_schema_length=None)


def _write(root: Path, table: str, frame: pl.DataFrame) -> Path:
    """Write a new part file; a temp name then a rename, so readers never see half a file."""
    folder = root / table
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{time.time_ns()}-{uuid4().hex[:8]}{_SUFFIX}"
    tmp = path.with_suffix(".tmp")
    frame.write_ipc(tmp, compression=_COMPRESSION)
    tmp.replace(path)
    return path


def _write_chunks(root: Path, table: str, chunks: Sequence[pl.DataFrame]) -> Path:
    """Write a table's chunks as one file; "diagonal_relaxed" unions differing columns."""
    return _write(root, table, pl.concat(chunks, how="diagonal_relaxed"))


def load(path: str | Path) -> pl.DataFrame:
    """Read one part file."""
    return pl.read_ipc(path)


def load_table(root: str | Path, table: str) -> pl.LazyFrame:
    """Scan every part file of a table; filter and select before ``collect()``."""
    return pl.scan_ipc(Path(root) / table / f"*{_SUFFIX}")


def _gil_enabled() -> bool:
    """True on any build that predates free-threading (Python < 3.13)."""
    check = getattr(sys, "_is_gil_enabled", None)
    return check() if check is not None else True


def _default_max_bytes() -> int:
    return psutil.virtual_memory().available // 4


class DataBuffer:
    """A thread-safe, memory-capped queue of table chunks waiting to be written to disk.

    Attributes:
        max_bytes: Memory cap for the queued chunks; one oversized chunk is let in alone.
            Defaults to a quarter of the available RAM.
    """

    def __init__(self, max_bytes: int | None = None) -> None:
        if max_bytes is None:
            max_bytes = _default_max_bytes()
        if max_bytes <= 0:
            raise log_error(log, ValueError(f"max_bytes must be positive, got {max_bytes}"))
        self.max_bytes = max_bytes
        self._chunks: deque[tuple[str, pl.DataFrame, int]] = deque()
        self._total_bytes = 0
        self._closed = False

        self._lock = threading.Lock()
        self._not_empty = threading.Condition(self._lock)
        self._not_full = threading.Condition(self._lock)
        log.info("buffer created: %s", self)

    def put(
        self, table: str, rows: Sequence[Any], timeout: float | None = None, **columns: Any
    ) -> None:
        """Queue rows for a table, waiting while the buffer is full.

        Args:
            table: The table to write to, usually a ``Table``.
            rows: Dataclasses, mappings or ``ROW_CONVERTERS`` types; one row each.
            timeout: Seconds to wait for room; None waits forever.
            **columns: Values added to every row, e.g. ``height=840_000``.
        """
        if not rows:
            return
        chunk = _to_frame(rows, columns)  # outside the lock: converting is the slow part
        size = int(chunk.estimated_size())
        with self._not_full:
            if not self._not_full.wait_for(lambda: self._closed or self._has_room(size), timeout):
                raise log_error(log, TimeoutError(f"buffer full for {timeout}s"))
            if self._closed:
                raise log_error(log, BufferClosed("cannot put() into a closed buffer"))
            self._chunks.append((table, chunk, size))
            self._total_bytes += size
            self._not_empty.notify()

    def get(self, timeout: float | None = None) -> tuple[str, pl.DataFrame]:
        """Take the oldest chunk, waiting while the buffer is empty."""
        with self._not_empty:
            if not self._not_empty.wait_for(lambda: self._closed or self._chunks, timeout):
                raise log_error(log, TimeoutError(f"buffer empty for {timeout}s"))
            if not self._chunks:
                raise BufferClosed("buffer is closed and empty")  # the normal end: no log
            table, chunk, size = self._chunks.popleft()
            self._total_bytes -= size
            self._not_full.notify_all()
            return table, chunk

    def drain(self) -> list[tuple[str, pl.DataFrame]]:
        """Take every queued chunk at once, oldest first."""
        return self._take(timeout=0)[0]

    def flush(self, root: str | Path) -> list[Path]:
        """Write everything queued now, one file per table; returns the files written."""
        by_table: dict[str, list[pl.DataFrame]] = {}
        for table, chunk in self.drain():
            by_table.setdefault(table, []).append(chunk)
        return [_write_chunks(Path(root), table, chunks) for table, chunks in by_table.items()]

    def run(self, root: str | Path, batch_rows: int = 100_000, max_delay: float = 60.0) -> None:
        """Writer loop for a thread: batch each table's rows into few, large files.

        A table is written once it has batch_rows rows or its oldest row has waited
        max_delay seconds; everything left is written when the buffer closes. Batched rows
        are out of the buffer, so they don't count toward max_bytes.

        Args:
            root: The folder holding one subfolder per table.
            batch_rows: Rows per file, at most; a single larger chunk is written whole.
            max_delay: Seconds a row may wait in a batch before it's written.
        """
        root = Path(root)
        pending: dict[str, list[pl.DataFrame]] = {}
        since: dict[str, float] = {}  # when each table's oldest pending row arrived
        while True:
            chunks, closed = self._take(timeout=max_delay)
            now = time.monotonic()
            for table, chunk in chunks:
                pending.setdefault(table, []).append(chunk)
                since.setdefault(table, now)
            for table in list(pending):
                rows = sum(chunk.height for chunk in pending[table])
                if closed or rows >= batch_rows or now - since[table] >= max_delay:
                    start = time.perf_counter()
                    path = _write_chunks(root, table, pending.pop(table))
                    del since[table]
                    elapsed = time.perf_counter() - start
                    log.debug("wrote %d rows to %s in %.3fs", rows, path, elapsed)
            if closed:
                return

    def _take(self, timeout: float | None) -> tuple[list[tuple[str, pl.DataFrame]], bool]:
        """Wait up to timeout for chunks, take them all; also report closed (nothing more)."""
        with self._not_empty:
            self._not_empty.wait_for(lambda: self._closed or self._chunks, timeout)
            chunks = [(table, chunk) for table, chunk, _ in self._chunks]
            self._chunks.clear()
            self._total_bytes = 0
            self._not_full.notify_all()
            return chunks, self._closed

    @property
    def total_bytes(self) -> int:
        with self._lock:
            return self._total_bytes

    def close(self) -> None:
        """Stop accepting rows; queued chunks can still be taken."""
        with self._lock:
            log.info(f"Closing buffer: {self}")
            self._closed = True
            self._not_empty.notify_all()
            self._not_full.notify_all()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def _has_room(self, size: int) -> bool:
        return not self._chunks or self._total_bytes + size <= self.max_bytes

    def __repr__(self) -> str:
        return (
            f"{type(self).__name__}("
            f"chunks={len(self._chunks)}, "
            f"used={self._total_bytes / _GIB:.2f} GiB, "
            f"max={self.max_bytes / _GIB:.2f} GiB, "
            f"closed={self._closed}, "
            f"gil={_gil_enabled()})"
        )
