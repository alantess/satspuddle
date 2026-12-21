from typing import BinaryIO

from satspuddle.utils.constants import COIN
from satspuddle.utils.log import get_logger, log_error

__all__ = ["btc_to_sats", "check_range", "check_size", "read_exact"]

log = get_logger("helpers")


def check_range(name: str, value: int, bounds: tuple[int, int]) -> None:
    """Raise ValueError unless value is within the inclusive (min, max) bounds."""
    lo, hi = bounds
    if not lo <= value <= hi:
        raise log_error(log, ValueError(f"{name} must be in [{lo}, {hi}], got {value}"))


def check_size(name: str, data: bytes, size: int) -> None:
    """Raise unless data is exactly size bytes (TypeError if it isn't bytes at all)."""
    if not isinstance(data, bytes | bytearray):
        raise log_error(log, TypeError(f"{name} must be bytes, got {type(data).__name__}"))
    if len(data) != size:
        raise log_error(log, ValueError(f"{name} must be {size} bytes, got {len(data)}"))


def read_exact(stream: BinaryIO, size: int, what: str = "data") -> bytes:
    """Read exactly size bytes; raise ValueError if the stream ends first.

    Args:
        stream: The stream to read from.
        size: How many bytes to read.
        what: What is being read, for the error message.
    """
    data = stream.read(size)
    if len(data) != size:
        raise log_error(log, ValueError(f"{what} truncated: wanted {size} bytes, got {len(data)}"))
    return data


def btc_to_sats(amount: float) -> int:
    """Convert a BTC amount, as the node's JSON-RPC reports it, to satoshis."""
    return round(amount * COIN)  # exact: 8 decimals fit a float up to 21M BTC
