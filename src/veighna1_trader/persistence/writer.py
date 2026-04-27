from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
from queue import Queue, Empty
from threading import Event, Thread
from typing import Any, Literal

from loguru import logger
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from src.veighna1_trader.persistence.models import DbBar, DbOrder, DbTrade, DbRiskReject, DbStrategyState


PersistKind = Literal["bar", "order", "trade", "risk_reject", "strategy_state"]


@dataclass(frozen=True)
class PersistEvent:
    kind: PersistKind
    payload: Any


@dataclass(frozen=True)
class RiskRejectRecord:
    dt: datetime
    strategy_id: str | None
    vt_symbol: str
    reason: str
    order_intent: dict


@dataclass(frozen=True)
class StrategyStateRecord:
    strategy_id: str
    vt_symbol: str
    updated_at: datetime
    state: dict


class PersistenceWriter:
    """
    单独线程将数据落库，避免阻塞 vnpy 事件线程。
    """

    def __init__(self, session_factory: sessionmaker[Session], max_queue_size: int = 50_000) -> None:
        self._sf = session_factory
        self._q: Queue[PersistEvent] = Queue(maxsize=max_queue_size)
        self._stop = Event()
        self._t = Thread(target=self._run, name="db-writer", daemon=True)

    def start(self) -> None:
        self._t.start()

    def stop(self, timeout_s: float = 5) -> None:
        self._stop.set()
        self._t.join(timeout=timeout_s)

    def put(self, kind: PersistKind, payload: Any) -> None:
        try:
            self._q.put_nowait(PersistEvent(kind=kind, payload=payload))
        except Exception:
            logger.exception("persistence queue overflow, drop event kind={}", kind)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                ev = self._q.get(timeout=0.5)
            except Empty:
                continue

            try:
                with self._sf() as session:
                    self._handle(session, ev)
                    session.commit()
            except Exception:
                logger.exception("db write failed kind={}", ev.kind)

    def _handle(self, session: Session, ev: PersistEvent) -> None:
        if ev.kind == "bar":
            b = ev.payload
            row = DbBar(
                vt_symbol=b.vt_symbol,
                interval=str(getattr(b, "interval", "1m") or "1m"),
                dt=b.datetime,
                open=b.open_price,
                high=b.high_price,
                low=b.low_price,
                close=b.close_price,
                volume=b.volume,
                source=getattr(b, "gateway_name", "live") or "live",
            )
            self._insert_ignore(session, row)
            return

        if ev.kind == "order":
            o = ev.payload
            row = DbOrder(
                vt_orderid=o.vt_orderid,
                vt_symbol=o.vt_symbol,
                gateway_name=o.gateway_name,
                orderid=o.orderid,
                direction=str(o.direction.value if o.direction else ""),
                offset=str(o.offset.value if o.offset else ""),
                type=str(o.type.value if o.type else ""),
                status=str(o.status.value if o.status else ""),
                price=o.price,
                volume=o.volume,
                traded=o.traded,
                dt=o.datetime,
                strategy_id=getattr(o, "reference", None),
                extra=getattr(o, "extra", None),
            )
            self._insert_ignore(session, row)
            return

        if ev.kind == "trade":
            t = ev.payload
            row = DbTrade(
                vt_tradeid=t.vt_tradeid,
                vt_orderid=t.vt_orderid,
                vt_symbol=t.vt_symbol,
                gateway_name=t.gateway_name,
                tradeid=t.tradeid,
                direction=str(t.direction.value if t.direction else ""),
                offset=str(t.offset.value if t.offset else ""),
                price=t.price,
                volume=t.volume,
                dt=t.datetime,
                strategy_id=getattr(t, "reference", None),
                extra=getattr(t, "extra", None),
            )
            self._insert_ignore(session, row)
            return

        if ev.kind == "risk_reject":
            r: RiskRejectRecord = ev.payload
            row = DbRiskReject(
                dt=r.dt,
                strategy_id=r.strategy_id,
                vt_symbol=r.vt_symbol,
                reason=r.reason,
                order_intent=r.order_intent,
            )
            session.add(row)
            return

        if ev.kind == "strategy_state":
            s: StrategyStateRecord = ev.payload
            # upsert: try insert then update on conflict (portable fallback)
            existing = (
                session.query(DbStrategyState)
                .filter(DbStrategyState.strategy_id == s.strategy_id)
                .one_or_none()
            )
            if existing:
                existing.vt_symbol = s.vt_symbol
                existing.updated_at = s.updated_at
                existing.state = s.state
            else:
                session.add(
                    DbStrategyState(
                        strategy_id=s.strategy_id,
                        vt_symbol=s.vt_symbol,
                        updated_at=s.updated_at,
                        state=s.state,
                    )
                )
            return

        raise ValueError(f"unknown persist kind: {ev.kind}")

    def _insert_ignore(self, session: Session, row: Any) -> None:
        session.add(row)
        try:
            session.flush()
        except IntegrityError:
            session.rollback()

