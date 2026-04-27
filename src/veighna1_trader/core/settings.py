from __future__ import annotations

from datetime import time
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field


class TimeWindow(BaseModel):
    start: time
    end: time


class LoggingConfig(BaseModel):
    level: str = "INFO"
    dir: Path = Path("./output/logs")


class MySqlConfig(BaseModel):
    host: str = "127.0.0.1"
    port: int = 3306
    user: str = "root"
    password: str = "root"
    database: str = "veighna1"
    charset: str = "utf8mb4"

    def sqlalchemy_url(self) -> str:
        # pymysql driver
        return (
            f"mysql+pymysql://{self.user}:{self.password}"
            f"@{self.host}:{self.port}/{self.database}"
            f"?charset={self.charset}"
        )


class TradingConfig(BaseModel):
    gateway_module: str = ""
    gateway_class: str = ""
    gateway_name: str = ""
    gateway_setting: dict[str, Any] = Field(default_factory=dict)
    contract_allowlist: list[str] = Field(default_factory=list)
    trading_time_windows: list[TimeWindow] = Field(default_factory=list)


class RiskConfig(BaseModel):
    max_notional: float = 200_000
    max_order_notional: float = 50_000
    max_orders_per_minute: int = 20


class StrategyLimits(BaseModel):
    max_notional: float | None = None
    trading_time_windows: list[TimeWindow] | None = None


class StrategySpec(BaseModel):
    strategy_id: str
    class_name: str
    vt_symbol: str
    enabled: bool = True
    params: dict[str, Any] = Field(default_factory=dict)
    limits: StrategyLimits = Field(default_factory=StrategyLimits)


class BacktestConfig(BaseModel):
    output_dir: Path = Path("./output/backtest")
    start: str = "2023-01-01"
    end: str = "2023-06-01"
    rate: float = 0.0003
    slippage: float = 1
    size: int = 10
    pricetick: float = 1
    capital: int = 100_000


class AppConfig(BaseModel):
    env: Literal["dev", "test", "prod"] = "dev"
    logging: LoggingConfig = Field(default_factory=LoggingConfig)
    mysql: MySqlConfig = Field(default_factory=MySqlConfig)
    trading: TradingConfig = Field(default_factory=TradingConfig)
    risk: RiskConfig = Field(default_factory=RiskConfig)
    strategies: list[StrategySpec] = Field(default_factory=list)
    backtest: BacktestConfig = Field(default_factory=BacktestConfig)


def load_config(path: str | Path) -> AppConfig:
    p = Path(path)
    raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    return AppConfig.model_validate(raw)

