"""
双均线策略族（两套完全独立的策略，互不干扰）：

1. BacktestDoubleMaStrategy — 回测/模拟模式
   - on_init: 使用 CtaEngine.load_bar() 从 MySQL 加载历史K线（由 engine 驱动重放）
   - on_bar: 接收 engine 重放的 1m bar，触发信号
   - 无 BarGenerator，纯接收 engine 重放的 bar

2. LiveDoubleMaStrategy — 实盘模式
   - on_init: 从今天历史K线加载 + 实时凑足 warmup_bar_count（默认 20 条）才开始交易
   - on_tick: 接收 CTP 真实行情，用 BarGenerator 聚合 1m K线，触发信号
   - 每分钟 K线实时写入 MySQL
   - warmup 期间不报信号，等够数后再激活

核心信号逻辑统一在 _generate_signal() 中，两套策略共享。
"""
from __future__ import annotations

from loguru import logger

from typing import ClassVar

from vnpy_ctastrategy import BarGenerator, ArrayManager, CtaTemplate
from vnpy.trader.object import TickData, BarData, TradeData, OrderData
from vnpy.trader.constant import Interval, Exchange

from src.veighna1_trader.persistence.writer import StrategyStateRecord


class DoubleMaStrategyMixin:
    """
    信号逻辑 Mixin — 所有策略共享同一套信号计算。
    继承此类并实现自己的 on_init/on_tick/on_bar。
    """

    author = "veighna1"

    # 实例属性类型注解（运行时由子类 on_init 赋值，IDE 需要类型提示）
    am: ClassVar[ArrayManager]
    pos: ClassVar[float]

    fast_window: int = 5
    slow_window: int = 20
    trade_size: int = 1
    warmup_bar_count: int = 20

    parameters = ["fast_window", "slow_window", "trade_size", "warmup_bar_count"]
    variables = ["fast_ma", "slow_ma", "bar_count", "trading_active"]

    fast_ma: float = 0.0
    slow_ma: float = 0.0
    bar_count: int = 0
    trading_active: bool = False   # warmup 完成后才 True，才能报信号

    def _generate_signal(self, bar: BarData) -> None:
        """
        双均线信号逻辑。trading_active=False 时只积累数据，不报信号。
        持仓规则：
          fast > slow  → 金叉：多头入场
          fast < slow  → 死叉：多头离场
        """
        self.fast_ma = float(self.am.sma(self.fast_window))
        self.slow_ma = float(self.am.sma(self.slow_window))

        if not self.trading_active:
            return

        self.write_log(
            f"[信号检查] bar_time={bar.datetime} close={bar.close_price} "
            f"fast={self.fast_ma:.2f} slow={self.slow_ma:.2f} "
            f"pos={self.pos} signal={'BUY' if self.fast_ma > self.slow_ma and self.pos <= 0 else 'SELL' if self.fast_ma < self.slow_ma and self.pos > 0 else 'HOLD'}"
        )

        if self.fast_ma > self.slow_ma and self.pos <= 0:
            self.write_log(f"[委托下单] BUY {self.trade_size}手@{bar.close_price}（fast={self.fast_ma:.2f} > slow={self.slow_ma:.2f}，pos={self.pos}）")
            self.buy(bar.close_price, self.trade_size)
        elif self.fast_ma < self.slow_ma and self.pos > 0:
            self.write_log(f"[委托下单] SELL {abs(self.pos)}手@{bar.close_price}（fast={self.fast_ma:.2f} < slow={self.slow_ma:.2f}，pos={self.pos}）")
            self.sell(bar.close_price, abs(self.pos))

    def _check_warmup_complete(self) -> None:
        """检查是否达到 warmup 阈值，达标后激活交易"""
        required = max(self.fast_window, self.slow_window, self.warmup_bar_count)
        if not self.trading_active and self.bar_count >= required:
            self.trading_active = True
            self.write_log(
                f"warmup 完成：{self.bar_count} 条K线，激活交易信号，"
                f"fast_ma={float(self.am.sma(self.fast_window)):.2f} slow_ma={float(self.am.sma(self.slow_window)):.2f}"
            )


# ──────────────────────────────────────────────
# 回测 / 模拟模式
# ──────────────────────────────────────────────

class BacktestDoubleMaStrategy(CtaTemplate, DoubleMaStrategyMixin):
    """
    回测/模拟专用策略。

    数据流向：
      MySQL 历史K线
        → CtaEngine.load_data() 读取
        → engine.run_backtesting() 重放为 BarData
        → on_bar 接收
        → _generate_signal() 计算信号
    """

    def on_init(self) -> None:
        self.write_log("BacktestDoubleMaStrategy init")

        self.am = ArrayManager(size=max(self.fast_window, self.slow_window, self.warmup_bar_count) + 10)
        self.bar_count = 0
        self.trading_active = False

        # CtaEngine.load_bar() 从 MySQL 加载历史数据，由 engine 重放
        self.load_bar(days=10, interval=Interval.MINUTE)
        self._check_warmup_complete()

        self.put_event()

    def on_tick(self, tick: TickData) -> None:
        pass

    def on_bar(self, bar: BarData) -> None:
        self.am.update_bar(bar)
        self.bar_count += 1
        if not self.am.inited:
            return

        self._check_warmup_complete()
        self._generate_signal(bar)
        self.put_event()

    def on_trade(self, trade: TradeData) -> None:
        self.put_event()

    def on_order(self, order: OrderData) -> None:
        self.put_event()


# ──────────────────────────────────────────────
# 实盘模式
# ──────────────────────────────────────────────

class LiveDoubleMaStrategy(CtaTemplate, DoubleMaStrategyMixin):
    """
    实盘专用策略。

    数据流向：
      CTP 实时 Tick
        → on_tick → BarGenerator 聚合 1m Bar
        → on_window_bar → 写库 + 积累 + _generate_signal()
        → 下单

    Warmup 逻辑（trading_active=False → True）：
      1. on_init: 从今天历史K线（DB）加载到 ArrayManager
      2. 实时凑足 warmup_bar_count 条后激活
      3. warmup 期间不报信号，只积累数据
    """

    def on_init(self) -> None:
        self.write_log("LiveDoubleMaStrategy init")

        self.bg = BarGenerator(
            self.on_bar,
            window=1,
            on_window_bar=self.on_window_bar,
            interval=Interval.MINUTE,
        )
        self.am = ArrayManager(
            size=max(self.fast_window, self.slow_window, self.warmup_bar_count) + 10
        )
        self.bar_count = 0
        self.trading_active = False

        self._load_today_history_from_db()  # _load_today_history_from_db 内部已调用 _check_warmup_complete

        self.put_event()

    def _get_db(self):
        return None  # removed, using inline get_database() calls

    def _load_today_history_from_db(self) -> None:
        """
        加载数据库中该合约最新的历史K线，用于 warmup 初始化。
        优先加载今日（北京时间）的K线；若今日无数据，则加载最近一个有数据的交易日。
        数据直接从 bars 表读取（_save_bar_to_db 写入的表），而非 vnpy ORM 的 dbbardata 表。
        """
        try:
            from datetime import datetime, timedelta
            import pymysql

            from vnpy.trader.setting import SETTINGS
            db_cfg = {k.replace("database.", ""): v
                      for k, v in SETTINGS.items() if k.startswith("database.")}

            local_now = datetime.now()
            today_local = local_now.date()
            vt_symbol = self.vt_symbol          # e.g. "sc2609.INE"

            conn = pymysql.connect(
                host=db_cfg.get("host", "localhost"),
                port=int(db_cfg.get("port", 3306)),
                user=db_cfg.get("user", "root"),
                password=db_cfg.get("password", ""),
                database=db_cfg.get("database", "vnpy"),
                charset="utf8mb4"
            )
            cur = conn.cursor()

            bars: list = []
            loaded_date: str = ""

            # 策略1：查今日 00:00 ~ 23:59:59（北京时间）
            today_start = datetime(today_local.year, today_local.month, today_local.day, 0, 0, 0)
            today_end   = datetime(today_local.year, today_local.month, today_local.day, 23, 59, 59)
            cur.execute(
                "SELECT dt, open, high, low, close, volume FROM bars "
                "WHERE vt_symbol=%s AND dt >= %s AND dt <= %s "
                "ORDER BY dt ASC",
                (vt_symbol, today_start, today_end)
            )
            rows = cur.fetchall()
            if rows:
                loaded_date = today_local.isoformat()
                bars = self._rows_to_bars(rows, vt_symbol)
            else:
                # 策略2：今日无数据 → 查最近7天内有数据的交易日
                for days_back in range(1, 8):
                    candidate_date = today_local - timedelta(days=days_back)
                    cand_start = datetime(candidate_date.year, candidate_date.month, candidate_date.day, 0, 0, 0)
                    cand_end   = datetime(candidate_date.year, candidate_date.month, candidate_date.day, 23, 59, 59)
                    cur.execute(
                        "SELECT dt, open, high, low, close, volume FROM bars "
                        "WHERE vt_symbol=%s AND dt >= %s AND dt <= %s "
                        "ORDER BY dt ASC",
                        (vt_symbol, cand_start, cand_end)
                    )
                    rows = cur.fetchall()
                    if rows:
                        loaded_date = candidate_date.isoformat()
                        bars = self._rows_to_bars(rows, vt_symbol)
                        self.write_log(
                            f"今日({today_local})无K线，改用最近交易日 {loaded_date}，"
                            f"共 {len(bars)} 根（最早={rows[0][0]}，最新={rows[-1][0]}）"
                        )
                        break

            cur.close()
            conn.close()

            if bars:
                self.write_log(
                    f"从DB加载K线 {vt_symbol}（{loaded_date}）共 {len(bars)} 根，"
                    f"最新={bars[-1].datetime}"
                )
                for bar in bars:
                    self.am.update_bar(bar)
                self.bar_count = len(bars)
                required = max(self.fast_window, self.slow_window, self.warmup_bar_count)
                if self.bar_count >= required:
                    self.write_log(
                        f"DB共 {self.bar_count} 条 >= {required}，尝试激活策略"
                    )
                else:
                    self.write_log(
                        f"DB {self.bar_count} 条 + 实时积累共需 {required} 条激活策略"
                    )
                self._check_warmup_complete()
            else:
                self.write_log("DB中无任何历史K线，实时从头积累")
                self.write_log(
                    f"将等待实时Tick凑足 {self.warmup_bar_count} 条K线后激活策略"
                )

        except Exception:
            self.write_log("从DB加载历史K线失败，继续实时积累")
            logger.exception("LiveDoubleMaStrategy 从DB加载K线失败")

    def _rows_to_bars(self, rows: list, vt_symbol: str) -> list:
        """将 bars 表查询结果行转成 BarData 对象"""
        symbol, exchange_str = vt_symbol.split(".", 1)
        exchange = Exchange[exchange_str]
        result = []
        for (dt, open_, high, low, close, volume) in rows:
            bar = BarData(
                symbol=symbol,
                exchange=exchange,
                datetime=dt,
                interval=Interval.MINUTE,
                open_price=float(open_),
                high_price=float(high),
                low_price=float(low),
                close_price=float(close),
                volume=float(volume),
                gateway_name="DB"
            )
            result.append(bar)
        return result

    def on_tick(self, tick: TickData) -> None:
        """接收 CTP 实时行情，交给 BarGenerator 聚合"""
        self.bg.update_tick(tick)

    def on_bar(self, bar: BarData) -> None:
        """收到原始 bar 也走 BarGenerator 聚合（保持一致）"""
        self.bg.update_bar(bar)

    def on_window_bar(self, bar: BarData) -> None:
        """BarGenerator 聚合出的 1m K线：写库 → 积累 → 检查warmup → 信号"""
        # 1. 写 MySQL（不影响策略执行，异常静默）
        try:
            self._save_bar_to_db(bar)
        except Exception:
            pass

        # 2. 填充 ArrayManager
        self.am.update_bar(bar)
        self.bar_count += 1

        # 3. 检查 warmup 是否完成
        if not self.trading_active:
            # 每 5 根 K 线输出一次积累进度（避免日志刷屏）
            if self.bar_count % 5 == 0:
                required = max(self.fast_window, self.slow_window, self.warmup_bar_count)
                self.write_log(
                    f"K线积累进度：{self.bar_count}/{required} 条，"
                    f"还需 {max(0, required - self.bar_count)} 条后激活"
                )
            self._check_warmup_complete()
            if self.trading_active:
                self.write_log(
                    f"策略激活！{self.bar_count} 条K线，"
                    f"fast_ma={self.fast_ma:.2f} slow_ma={self.slow_ma:.2f}"
                )

        # 4. 计算信号（trading_active=False 时 _generate_signal 内部直接 return）
        self._generate_signal(bar)
        self.put_event()

    def _save_bar_to_db(self, bar: BarData) -> None:
        """将每分钟 K线写入 MySQL（按 symbol+exchange+datetime 去重）"""
        from vnpy.trader.database import get_database
        db = get_database()
        db.save_bar_data([bar])

    def on_trade(self, trade: TradeData) -> None:
        # 持仓快照落库（通过 cta_engine 注入的 persist_writer）
        writer = getattr(self.cta_engine, "persist_writer", None)
        if writer:
            try:
                writer.put(
                    "strategy_state",
                    StrategyStateRecord(
                        strategy_id=self.strategy_name,
                        vt_symbol=self.vt_symbol,
                        updated_at=trade.datetime,
                        state={
                            "pos": self.pos,
                            "fast_ma": float(self.fast_ma),
                            "slow_ma": float(self.slow_ma),
                            "bar_count": self.bar_count,
                            "trading_active": self.trading_active,
                            "last_trade_price": float(trade.price),
                            "last_trade_volume": float(trade.volume),
                        },
                    ),
                )
            except Exception:
                pass

        self.put_event()

    def on_order(self, order: OrderData) -> None:
        self.put_event()
