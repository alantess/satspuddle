"""Rich-formatted loggers, one per component, sharing one console.

Typical usage example:

    log = get_logger("tx_parser")
    log.debug("parsed %d inputs", n)
    raise log_error(log, ValueError("extra bytes after transaction"))
"""

import logging

from rich.console import Console, ConsoleRenderable
from rich.logging import RichHandler
from rich.text import Text

# Shared so other Rich renderables (e.g. progress bars) draw cleanly alongside log output.
console = Console()


class _ComponentHandler(RichHandler):
    """A RichHandler that prefixes each message with its component's name.

    Attributes:
        component_name: The prefix, e.g. "[tx_parser]".
    """

    def __init__(self, component_name: str, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.component_name = f"[{component_name}]"
        self.setFormatter(logging.Formatter(fmt="%(message)s"))

    def render_message(self, record: logging.LogRecord, message: str) -> ConsoleRenderable:
        rendered = super().render_message(record, message)
        if not isinstance(rendered, Text):
            return rendered
        return Text.assemble(Text(self.component_name, style="bold white"), " ", rendered)


def get_logger(component_name: str, level: str = "INFO") -> logging.Logger:
    """Return the logger for a component, configuring it on first use.

    Args:
        component_name: The logger's name, shown before each message.
        level: The log level, applied only when the logger is first configured.
    """
    logger = logging.getLogger(component_name)

    # If the logger already has handlers, it was already initialized. Return it.
    # (Not hasHandlers(): that also sees ancestors, e.g. absl's root handler.)
    if logger.handlers:
        return logger

    logger.setLevel(level)

    # Prevent this logger from passing events to the root logger (avoids duplicates)
    logger.propagate = False

    # Configure the Rich handler
    handler = _ComponentHandler(
        component_name,
        console=console,
        show_time=True,
        omit_repeated_times=False,
        show_level=True,
        show_path=False,
        markup=True,
        rich_tracebacks=True,
    )

    logger.addHandler(handler)

    return logger


def log_error[E: BaseException](logger: logging.Logger, exc: E) -> E:
    """Log exc as an error and return it, for ``raise log_error(log, ValueError(...))``."""
    logger.error("%s: %s", type(exc).__name__, exc)
    return exc
