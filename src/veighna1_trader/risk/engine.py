from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time
from threading import Lock

from loguru import logger

from src.veighna1_trader.core.settings import RiskConfig, TimeWindow, TradingConfig


@dataclass(frozen=True)
class OrderIntent:
    strategy_id: str
    vt_symbol: str
    direction: str
    offset: str
    price: float
    volume: float
    size: float

    @property
    def notional(self) -> float:
        return float(self.price) * float(self.volume) * float(self.size)


class RiskReject(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _in_windows(now_t: time, windows: list[TimeWindow]) -> bool:
    for w in windows:
        if w.start <= now_t <= w.end:
            return True
    return False


class RiskEngine:
    """
    生产级风控最小集合（可扩展）：
    - 合约白名单
    - 交易时段
    - 组合/策略最大名义金额
    - 单笔最大名义金额
    - 下单频率（每策略每合约）
    """

    def __init__(self, risk: RiskConfig, trading: TradingConfig) -> None:
        self._risk = risk
        self._trading = trading

        self._lock = Lock()
        self._minute_bucket: dict[tuple[str, str, int], int] = {}

    def check_contract_allowlist(self, vt_symbol: str) -> None:
        allow = self._trading.contract_allowlist
        if allow and vt_symbol not in allow:
            raise RiskReject(f"vt_symbol not in allowlist: {vt_symbol}")

    def check_trading_time(self, now: datetime, windows: list[TimeWindow] | None = None) -> None:
        ws = windows if windows is not None else self._trading.trading_time_windows
        if ws and not _in_windows(now.time(), ws):
            raise RiskReject(f"outside trading time windows: now={now.time().isoformat()}")

    def check_notional(self, intent: OrderIntent, *, max_notional: float | None = None) -> None:
        cap = max_notional if max_notional is not None else self._risk.max_notional
        if intent.notional > cap:
            raise RiskReject(f"order notional exceed max_notional: {intent.notional:.2f} > {cap:.2f}")

        if intent.notional > self._risk.max_order_notional:
            raise RiskReject(
                f"order notional exceed max_order_notional: {intent.notional:.2f} > {self._risk.max_order_notional:.2f}"
            )

    def check_rate_limit(self, strategy_id: str, vt_symbol: str, now: datetime) -> None:
        minute_key = int(now.timestamp() // 60)
        k = (strategy_id, vt_symbol, minute_key)
        with self._lock:
            cnt = self._minute_bucket.get(k, 0) + 1
            self._minute_bucket[k] = cnt
        if cnt > self._risk.max_orders_per_minute:
            raise RiskReject(f"rate limit exceeded: {cnt}/{self._risk.max_orders_per_minute} per minute")

    def validate(
        self,
        *,
        intent: OrderIntent,
        now: datetime,
        strategy_time_windows: list[TimeWindow] | None = None,
        strategy_max_notional: float | None = None,
    ) -> None:
        self.check_contract_allowlist(intent.vt_symbol)
        self.check_trading_time(now, strategy_time_windows)
        self.check_rate_limit(intent.strategy_id, intent.vt_symbol, now)
        self.check_notional(intent, max_notional=strategy_max_notional)

    def log_accept(self, intent: OrderIntent) -> None:
        logger.debug(
            "risk accept strategy={} symbol={} notional={:.2f}",
            intent.strategy_id,
            intent.vt_symbol,
            intent.notional,
        )

