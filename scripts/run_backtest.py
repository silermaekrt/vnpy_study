"""
回测脚本 — 基于 MySQL 历史K线执行策略回测。

两套脚本完全独立：
  scripts/run_backtest.py  →  回测（读MySQL历史数据，不连接CTP）
  scripts/run_live.py      →  实盘（接CTP实时行情）

用法：
  python scripts/run_backtest.py --config config/backtest.yaml
"""
from __future__ import annotations

import argparse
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
from src.veighna1_trader.core.strategy_loader import load_strategy_class_from_local_folder
from src.veighna1_trader.charts.kline import export_kline_html

from datetime import datetime

from vnpy.trader.constant import Interval
from vnpy.trader.setting import SETTINGS
from vnpy_ctastrategy.backtesting import BacktestingEngine


def main() -> None:
    parser = argparse.ArgumentParser(description="回测引擎")
    parser.add_argument("--config", required=True, help="配置文件路径，如 config/backtest.yaml")
    args = parser.parse_args()

    cfg = load_config(args.config)
    setup_logging(cfg.logging)

    # 配置 MySQL 数据源（回测引擎会从这里读取历史K线）
    SETTINGS["database.name"] = "mysql"
    SETTINGS["database.host"] = cfg.mysql.host
    SETTINGS["database.port"] = cfg.mysql.port
    SETTINGS["database.user"] = cfg.mysql.user
    SETTINGS["database.password"] = cfg.mysql.password
    SETTINGS["database.database"] = cfg.mysql.database

    enabled = [s for s in cfg.strategies if s.enabled]
    if not enabled:
        raise SystemExit("backtest.yaml 中没有 enabled=true 的策略")

    spec = enabled[0]
    strategy_class = load_strategy_class_from_local_folder(spec.class_name)

    logger.info("回测配置：策略={} 合约={} 区间={}~{}",
                spec.class_name, spec.vt_symbol,
                cfg.backtest.start, cfg.backtest.end)

    # 初始化回测引擎
    bt = BacktestingEngine()
    bt.set_parameters(
        vt_symbol=spec.vt_symbol,
        interval=Interval.MINUTE,
        start=datetime.fromisoformat(cfg.backtest.start),
        end=datetime.fromisoformat(cfg.backtest.end),
        rate=cfg.backtest.rate,
        slippage=cfg.backtest.slippage,
        size=cfg.backtest.size,
        pricetick=cfg.backtest.pricetick,
        capital=cfg.backtest.capital,
    )
    bt.add_strategy(strategy_class, spec.params)

    # 加载 MySQL 历史数据
    bt.load_data()

    # 运行回测
    bt.run_backtesting()

    # 统计结果
    bt.calculate_result()
    stats = bt.calculate_statistics()
    logger.info("回测统计：\n{}", stats)

    # 导出 K线图
    out_dir = Path(cfg.backtest.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    html = out_dir / f"{spec.strategy_id}_{spec.vt_symbol.replace('.', '_')}.html"
    export_kline_html(
        bars=bt.history_data,
        trades=bt.trades.values(),
        title=f"[回测] {spec.strategy_id} {spec.vt_symbol}",
        out_html=html,
    )
    logger.info("K线图已导出：{}", html)


if __name__ == "__main__":
    main()
