from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Float, Integer, String, UniqueConstraint, Index
from sqlalchemy.dialects.mysql import DATETIME
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class DbBar(Base):
    __tablename__ = "bars"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    vt_symbol: Mapped[str] = mapped_column(String(64), nullable=False)
    interval: Mapped[str] = mapped_column(String(16), nullable=False, default="1m")
    dt: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False)

    open: Mapped[float] = mapped_column(Float, nullable=False, default=0)
    high: Mapped[float] = mapped_column(Float, nullable=False, default=0)
    low: Mapped[float] = mapped_column(Float, nullable=False, default=0)
    close: Mapped[float] = mapped_column(Float, nullable=False, default=0)
    volume: Mapped[float] = mapped_column(Float, nullable=False, default=0)

    source: Mapped[str] = mapped_column(String(32), nullable=False, default="live")

    __table_args__ = (
        UniqueConstraint("vt_symbol", "interval", "dt", "source", name="uq_bar_symbol_interval_dt_source"),
        Index("ix_bars_symbol_dt", "vt_symbol", "dt"),
    )


class DbOrder(Base):
    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    vt_orderid: Mapped[str] = mapped_column(String(128), nullable=False)
    vt_symbol: Mapped[str] = mapped_column(String(64), nullable=False)
    gateway_name: Mapped[str] = mapped_column(String(32), nullable=False)
    orderid: Mapped[str] = mapped_column(String(64), nullable=False)

    direction: Mapped[str] = mapped_column(String(16), nullable=False)
    offset: Mapped[str] = mapped_column(String(16), nullable=False)
    type: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)

    price: Mapped[float] = mapped_column(Float, nullable=False, default=0)
    volume: Mapped[float] = mapped_column(Float, nullable=False, default=0)
    traded: Mapped[float] = mapped_column(Float, nullable=False, default=0)

    dt: Mapped[datetime | None] = mapped_column(DATETIME(fsp=6), nullable=True)
    strategy_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    extra: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    __table_args__ = (
        UniqueConstraint("vt_orderid", name="uq_orders_vt_orderid"),
        Index("ix_orders_symbol_dt", "vt_symbol", "dt"),
        Index("ix_orders_strategy", "strategy_id"),
    )


class DbTrade(Base):
    __tablename__ = "trades"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    vt_tradeid: Mapped[str] = mapped_column(String(128), nullable=False)
    vt_orderid: Mapped[str] = mapped_column(String(128), nullable=False)
    vt_symbol: Mapped[str] = mapped_column(String(64), nullable=False)
    gateway_name: Mapped[str] = mapped_column(String(32), nullable=False)
    tradeid: Mapped[str] = mapped_column(String(64), nullable=False)

    direction: Mapped[str] = mapped_column(String(16), nullable=False)
    offset: Mapped[str] = mapped_column(String(16), nullable=False)

    price: Mapped[float] = mapped_column(Float, nullable=False, default=0)
    volume: Mapped[float] = mapped_column(Float, nullable=False, default=0)

    dt: Mapped[datetime | None] = mapped_column(DATETIME(fsp=6), nullable=True)
    strategy_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    extra: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    __table_args__ = (
        UniqueConstraint("vt_tradeid", name="uq_trades_vt_tradeid"),
        Index("ix_trades_symbol_dt", "vt_symbol", "dt"),
        Index("ix_trades_strategy", "strategy_id"),
    )


class DbStrategyState(Base):
    __tablename__ = "strategy_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    strategy_id: Mapped[str] = mapped_column(String(64), nullable=False)
    vt_symbol: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False)
    state: Mapped[dict] = mapped_column(JSON, nullable=False)

    __table_args__ = (
        UniqueConstraint("strategy_id", name="uq_strategy_state_strategy_id"),
    )


class DbRiskReject(Base):
    __tablename__ = "risk_rejects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dt: Mapped[datetime] = mapped_column(DATETIME(fsp=6), nullable=False)
    strategy_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    vt_symbol: Mapped[str] = mapped_column(String(64), nullable=False)
    reason: Mapped[str] = mapped_column(String(512), nullable=False)
    order_intent: Mapped[dict] = mapped_column(JSON, nullable=False)

    __table_args__ = (
        Index("ix_risk_rejects_symbol_dt", "vt_symbol", "dt"),
        Index("ix_risk_rejects_strategy", "strategy_id"),
    )

