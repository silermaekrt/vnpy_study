from __future__ import annotations

import sys
from pathlib import Path

from loguru import logger

from .settings import LoggingConfig


def setup_logging(cfg: LoggingConfig) -> None:
    log_dir = Path(cfg.dir)
    log_dir.mkdir(parents=True, exist_ok=True)

    logger.remove()
    logger.add(sys.stderr, level=cfg.level)
    logger.add(
        str(log_dir / "veighna1_{time:YYYYMMDD}.log"),
        level=cfg.level,
        rotation="10 MB",
        retention="14 days",
        enqueue=True,
        backtrace=True,
        diagnose=False,
    )

