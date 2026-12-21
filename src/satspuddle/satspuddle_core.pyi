"""Type stubs for satspuddle.satspuddle_core, the C++ block pipeline.

Typical usage example:

    with BlockPipeline(Path.home() / ".bitcoin/blocks", range(840_000, 841_000)) as pipeline:
        for batch in pipeline:
            fees = pl.DataFrame(batch.tx_fees)
"""

from collections.abc import Sequence
from os import PathLike
from typing import Self

class ArrowTable:
    """A read-only table; ``pl.DataFrame(table)`` reads it."""

    def __len__(self) -> int: ...
    def __arrow_c_array__(
        self, requested_schema: object | None = None
    ) -> tuple[object, object]: ...

class Batch:
    """The tables for some consecutive requested heights.

    Attributes:
        blocks: One row per block.
        tx_fees: One row per transaction, without the coinbases.
        block_fees: One row per block: fee totals and percentiles.
        refused: Heights that could not be loaded and are in no table, each with the reason.
    """

    @property
    def blocks(self) -> ArrowTable: ...
    @property
    def tx_fees(self) -> ArrowTable: ...
    @property
    def block_fees(self) -> ArrowTable: ...
    @property
    def refused(self) -> list[tuple[int, str]]: ...

class BlockPipeline:
    """Yields batches in height order, loaded by C++ threads from the node's block files."""

    def __init__(
        self,
        blocks_dir: str | PathLike[str],
        heights: Sequence[int],
        *,
        threads: int | None = None,
        min_depth: int = 6,
    ) -> None:
        """Index the block files and start loading.

        Args:
            blocks_dir: The node's ``blocks`` folder; not a pruned node's.
            heights: Increasing, gaps allowed.
            threads: 1 to 64; None uses one per CPU, up to 16.
            min_depth: How many blocks must be on top of the highest height.
        """
    def __iter__(self) -> Self: ...
    def __next__(self) -> Batch: ...
    def close(self) -> None: ...
    def __enter__(self) -> Self: ...
    def __exit__(self, *exc_info: object) -> None: ...

# For tests. The undo data comes without its checksum.
def _block_batch(block: bytes, undo: bytes, height: int) -> Batch: ...
def _double_sha256(data: bytes) -> bytes: ...
