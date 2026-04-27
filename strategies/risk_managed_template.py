from __future__ import annotations

from vnpy.trader.constant import Direction, Offset
from vnpy.trader.object import TickData, BarData, OrderData, TradeData
from vnpy_ctastrategy import CtaTemplate

from src.veighna1_trader.core.live_service import risk_guard_send_order
from src.veighna1_trader.risk.engine import RiskReject


class RiskManagedCtaTemplate(CtaTemplate):
    """
    在 vnpy_ctastrategy.CtaTemplate 之上增加统一风控前置能力。

    约定：
    - strategy_name == config.strategies[*].strategy_id
    - cta_engine 上挂载：
        - risk_engine
        - persist_writer
        - strategy_specs
    """

    def send_order(
        self,
        direction: Direction,
        offset: Offset,
        price: float,
        volume: float,
        stop: bool = False,
        lock: bool = False,
        net: bool = False,
    ) -> list:
        if not self.trading:
            return []

        risk_engine = getattr(self.cta_engine, "risk_engine", None)
        writer = getattr(self.cta_engine, "persist_writer", None)
        specs = getattr(self.cta_engine, "strategy_specs", None)

        if not risk_engine or not writer or not specs:
            # 允许在回测或不启用风控的模式下直接下单
            return self.cta_engine.send_order(self, direction, offset, price, volume, stop, lock, net)

        size = float(self.get_size())

        try:
            risk_guard_send_order(
                risk_engine=risk_engine,
                writer=writer,
                strategy_specs=specs,
                strategy_id=self.strategy_name,
                vt_symbol=self.vt_symbol,
                direction=direction,
                offset=offset,
                price=price,
                volume=volume,
                size=size,
            )
        except RiskReject:
            # 被风控拒绝，返回空订单号列表（并已落库拒单原因）
            return []

        return self.cta_engine.send_order(self, direction, offset, price, volume, stop, lock, net)

