from __future__ import annotations

import argparse
import sys
from pathlib import Path

from loguru import logger

# Ensure project root importable when running as a script
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._bootstrap import bootstrap_src_path  # noqa: E402

bootstrap_src_path()

from src.veighna1_trader.core.logging import setup_logging
from src.veighna1_trader.core.settings import load_config
from src.veighna1_trader.persistence.db import create_mysql_engine
from src.veighna1_trader.persistence.models import Base


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    args = parser.parse_args()

    cfg = load_config(args.config)
    setup_logging(cfg.logging)

    engine = create_mysql_engine(cfg.mysql)
    logger.info("Creating tables if not exists ...")
    Base.metadata.create_all(engine)
    logger.info("DB init done.")


if __name__ == "__main__":
    main()

