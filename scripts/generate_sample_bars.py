"""
为 sc2609.INE 生成合成 1m K线数据并存入 MySQL，用于策略回测演示。
数据是随机生成的仅供演示，实盘请接入真实数据源（天勤/通达信等）。

用法：
    python scripts/generate_sample_bars.py
"""
from __future__ import annotations

import sys
import random
from pathlib import Path
from datetime import datetime, timedelta

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._bootstrap import bootstrap_src_path
bootstrap_src_path()

from vnpy.trader.setting import SETTINGS
SETTINGS["database.name"] = "mysql"
SETTINGS["database.host"] = "localhost"
SETTINGS["database.port"] = 3306
SETTINGS["database.user"] = "root"
SETTINGS["database.password"] = "zjt123456"
SETTINGS["database.database"] = "vnpy"

from vnpy.trader.database import get_database
from vnpy.trader.object import BarData
from vnpy.trader.constant import Exchange, Interval


def generate_sc2609_bars():
    """
    为 sc2609.INE 生成过去 5 个交易日的 1m K线。
    规则参考：
    - 原油主力合约跳空大，趋势明显，适合均线策略演示
    - 假设：开盘 580 左右，波动范围 570~600
    - 合成数据仅供策略演示使用
    """
    bars: list[BarData] = []

    # 过去 5 个交易日
    base_date = datetime(2026, 4, 27)
    trading_days = []
    for i in range(1, 8):
        d = base_date - timedelta(days=i)
        # 跳过周末
        if d.weekday() < 5:
            trading_days.append(d.replace(hour=0, minute=0, second=0, microsecond=0))
    trading_days.reverse()

    base_price = 580.0
    current_price = base_price

    for day in trading_days:
        # 每天有日盘 3 段：上午 9:00-10:15/10:30-11:30，下午 13:30-14:30（简化）
        sessions = [
            (9, 0, 10, 15),
            (10, 30, 11, 30),
            (13, 30, 14, 30),
        ]

        day_trend = random.uniform(-5, 5)  # 每天的趋势偏移

        for hour_s, min_s, hour_e, min_e in sessions:
            session_start = day.replace(hour=hour_s, minute=min_s)
            minutes = (hour_e * 60 + min_e) - (hour_s * 60 + min_s)

            for m in range(minutes):
                dt = session_start + timedelta(minutes=m)

                # 价格随机游走
                delta = random.gauss(0, 0.3) + day_trend * 0.01
                current_price = max(570.0, min(600.0, current_price + delta))

                open_ = current_price + random.uniform(-0.1, 0.1)
                high = max(open_, current_price) + abs(random.uniform(0, 0.3))
                low = min(open_, current_price) - abs(random.uniform(0, 0.3))
                close = current_price
                volume = random.randint(10, 200)

                bar = BarData(
                    symbol="sc2609",
                    exchange=Exchange.INE,
                    datetime=dt,
                    interval=Interval.MINUTE,
                    gateway_name="db",
                    open_price=round(open_, 1),
                    high_price=round(high, 1),
                    low_price=round(low, 1),
                    close_price=round(close, 1),
                    volume=float(volume),
                    turnover=0,
                    open_interest=0,
                )
                bars.append(bar)

    return bars


def main():
    print("=" * 60)
    print("合成 K线数据生成")
    print("=" * 60)

    print("\n[1] 生成 sc2609.INE 1m K线数据...")
    bars = generate_sc2609_bars()
    print(f"    共生成 {len(bars)} 根 1m K线")
    if bars:
        print(f"    时间范围: {bars[0].datetime} ~ {bars[-1].datetime}")

    print("\n[2] 连接 MySQL 数据库...")
    db = get_database()
    print(f"    数据库驱动: {type(db).__module__}.{type(db).__name__}")

    print("\n[3] 写入 K线数据...")
    batch_size = 500
    for i in range(0, len(bars), batch_size):
        batch = bars[i : i + batch_size]
        ok = db.save_bar_data(batch)
        print(f"    写入 {len(batch)} 根K线 ... {'成功' if ok else '失败'}")

    print("\n[4] 验证写入结果...")
    overviews = db.get_bar_overview()
    print(f"    当前数据库共有 {len(overviews)} 张K线表：")
    for o in overviews:
        print(f"      {o.symbol}.{o.exchange.value} {o.interval.value} | "
              f"count={o.count} | {o.start} ~ {o.end}")

    print("\n[5] 验证 sc2609.INE 数据可读...")
    if bars:
        sample = db.load_bar_data(
            symbol="sc2609",
            exchange=Exchange.INE,
            interval=Interval.MINUTE,
            start=bars[0].datetime,
            end=bars[-1].datetime,
        )
        print(f"    读取到 {len(sample)} 根K线")

    print("\n" + "=" * 60)
    print("完成！策略重启后将自动从 MySQL 加载历史K线初始化指标。")
    print("=" * 60)


if __name__ == "__main__":
    main()
