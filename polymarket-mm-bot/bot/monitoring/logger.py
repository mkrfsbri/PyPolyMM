"""Structured Rich console logger + file logger."""
from __future__ import annotations

import logging
import os
from datetime import datetime
from pathlib import Path

from rich.console import Console
from rich.logging import RichHandler

_console = Console()


def setup_logging(level: str = "INFO", log_dir: str = "logs") -> None:
    """Configure Rich console logging + rotating file logging."""
    Path(log_dir).mkdir(exist_ok=True)

    log_level = getattr(logging, level.upper(), logging.INFO)
    date_str = datetime.utcnow().strftime("%Y-%m-%d")
    log_file = os.path.join(log_dir, f"bot_{date_str}.log")

    # Rich handler for terminal
    rich_handler = RichHandler(
        console=_console,
        show_time=True,
        show_level=True,
        show_path=False,
        markup=True,
        rich_tracebacks=True,
        log_time_format="[%H:%M:%S]",
    )
    rich_handler.setLevel(log_level)

    # File handler
    file_handler = logging.FileHandler(log_file, encoding="utf-8")
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(
        logging.Formatter("%(asctime)s [%(levelname)s] [%(name)s] %(message)s")
    )

    root = logging.getLogger()
    root.setLevel(logging.DEBUG)
    root.addHandler(rich_handler)
    root.addHandler(file_handler)

    # Silence noisy third-party loggers
    for noisy in ["websockets", "httpx", "asyncio", "aiohttp"]:
        logging.getLogger(noisy).setLevel(logging.WARNING)
