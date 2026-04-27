from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from loguru import logger
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

from vnpy.trader.engine import MainEngine
from vnpy.trader.object import OrderRequest


class ExecutionError(Exception):
    pass


@dataclass(frozen=True)
class RoutedOrder:
    vt_orderid: str
    sent_at: datetime


class OrderRouter:
    """
    订单路由层（可扩展）：
    - 统一封装 send_order
    - 可在此加入重试、幂等键、熔断、降级到人工等策略
    """

    def __init__(self, main_engine: MainEngine) -> None:
        self.main_engine = main_engine

    @retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=0.2, min=0.2, max=2),
        retry=retry_if_exception_type(ExecutionError),
    )
    def send_order(self, req: OrderRequest, gateway_name: str) -> RoutedOrder:
        try:
            vt_orderid = self.main_engine.send_order(req, gateway_name)
            if not vt_orderid:
                raise ExecutionError("send_order returned empty vt_orderid")
            return RoutedOrder(vt_orderid=vt_orderid, sent_at=datetime.now())
        except ExecutionError:
            raise
        except Exception as e:
            logger.exception("send_order exception")
            raise ExecutionError(str(e)) from e

