"""
实盘脚本 — 连接 CTP 接收实时行情，执行策略自动交易。

两套脚本完全独立：
  scripts/run_backtest.py  →  回测（读MySQL历史数据，不连接CTP）
  scripts/run_live.py       →  实盘（接CTP实时行情，实时下单）

用法：
  python scripts/run_live.py --config config/app.yaml
"""
from __future__ import annotations

import argparse
import time
import sys
from pathlib import Path

from loguru import logger

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._bootstrap import bootstrap_src_path

bootstrap_src_path()

from src.veighna1_trader.core.logging import setup_logging
from src.veighna1_trader.core.settings import load_config
from src.veighna1_trader.core.live_service import LiveTradingService


def main() -> None:
    parser = argparse.ArgumentParser(description="实盘交易服务")
    parser.add_argument("--config", default="config/app.yaml",
                        help="配置文件路径，默认 config/app.yaml")
    args = parser.parse_args()

    cfg = load_config(args.config)
    setup_logging(cfg.logging)

    logger.info("=" * 50)
    logger.info("实盘交易服务启动")
    logger.info("策略: {}", [s.strategy_id for s in cfg.strategies if s.enabled])
    logger.info("=" * 50)

    svc = LiveTradingService(cfg)
    svc.start()

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        logger.info("Shutdown requested.")
        svc.stop()


if __name__ == "__main__":
    main()
