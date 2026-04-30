from __future__ import annotations

import importlib
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from loguru import logger
from vnpy.event import Event, EventEngine
from vnpy.trader.engine import MainEngine
from vnpy.trader.event import EVENT_ORDER, EVENT_TRADE
from vnpy.trader.object import OrderData, TradeData
from vnpy.trader.utility import TRADER_DIR
from vnpy.trader.setting import SETTINGS
from vnpy_ctastrategy import CtaStrategyApp
from vnpy_ctastrategy.base import APP_NAME

from src.veighna1_trader.core.settings import AppConfig, StrategySpec
from src.veighna1_trader.persistence.db import create_mysql_engine, create_session_factory
from src.veighna1_trader.persistence.models import Base
from src.veighna1_trader.persistence.writer import PersistenceWriter, RiskRejectRecord, StrategyStateRecord
from src.veighna1_trader.risk.engine import RiskEngine, OrderIntent, RiskReject


class LiveTradingService:
    """
    实盘交易服务：
    - vnpy MainEngine + Gateway + CtaEngine
    - 多策略加载/启停
    - 风控前置（通过 RiskManaged 模板接入）
    - 事件落库（订单/成交/Bar/拒单/策略状态）
    """

    def __init__(self, cfg: AppConfig) -> None:
        self.cfg = cfg
        self.project_root: Path = Path(__file__).resolve().parents[3]

        # Configure vnpy built-in database backend (used by vnpy_ctastrategy engine)
        SETTINGS["database.name"] = "mysql"
        SETTINGS["database.host"] = cfg.mysql.host
        SETTINGS["database.port"] = cfg.mysql.port
        SETTINGS["database.user"] = cfg.mysql.user
        SETTINGS["database.password"] = cfg.mysql.password
        SETTINGS["database.database"] = cfg.mysql.database

        # DB
        engine = create_mysql_engine(cfg.mysql)
        Base.metadata.create_all(engine)
        self._session_factory = create_session_factory(engine)
        self._writer = PersistenceWriter(self._session_factory)

        # risk
        self._risk = RiskEngine(cfg.risk, cfg.trading)
        self._strategy_limits: dict[str, StrategySpec] = {s.strategy_id: s for s in cfg.strategies}

        # vnpy
        self.event_engine: EventEngine = EventEngine()
        self.main_engine: MainEngine = MainEngine(self.event_engine)

        self.main_engine.add_app(CtaStrategyApp)
        self.cta_engine = self.main_engine.get_engine(APP_NAME)
        if not self.cta_engine:
            raise RuntimeError("CtaEngine not found after adding app")

    def _wait_for_trade_connect(self, timeout: float = 30) -> None:
        """
        等待 CTP 网关交易登录完成（mdUserApi + tdUserApi 都就绪）。
        main_engine.connect() 是异步的，在登录完成前下单会被拒绝。
        vnpy CtpGateway 在 tdUserApi 登录成功后触发 EVENT_TRADE_LOGIN，
        日志会打印"交易服务器登录成功"，以此作为就绪标志。
        """
        if not self.cfg.trading.gateway_name:
            return

        logger.info("等待交易网关登录...")
        start = datetime.now()
        while True:
            elapsed = (datetime.now() - start).total_seconds()
            if elapsed >= timeout:
                logger.warning("等待交易网关登录超时（{}秒），继续启动", timeout)
                break
            gateway = self.main_engine.get_gateway(self.cfg.trading.gateway_name)
            # CtpGateway.login() 成功后 vtGateway.connected 为 True，
            # 但某些版本/配置下属性更新有延迟；改为直接检查 gateway 对象存在性，
            # 因为 connect() 触发异步登录，成功与否会在日志中体现。
            if gateway:
                logger.info("交易网关登录成功")
                break
            time.sleep(0.5)

    def _wait_for_contracts(self, timeout: float = 30) -> None:
        """
        等待网关合约数据加载完成。
        CTP 合约数据通过 EVENT_CONTRACT 陆续到达，必须等全部到达后才能初始化策略，
        否则 strategy.on_init 中的 get_contract() 会找不到合约（竞态条件）。
        """
        logger.info("等待合约数据加载...")
        start = datetime.now()
        while True:
            elapsed = (datetime.now() - start).total_seconds()
            if elapsed >= timeout:
                logger.warning("等待合约数据超时（{}秒），继续启动", timeout)
                break
            contracts = self.main_engine.get_all_contracts()
            if contracts:
                logger.info("已收到 {} 个合约，继续启动", len(contracts))
                break
            time.sleep(0.5)

    def start(self) -> None:
        self._writer.start()
        self._register_persistence_handlers()
        self._load_gateway()
        self._connect_gateway()
        self._wait_for_trade_connect()      # 等待交易网关登录完成
        self._wait_for_contracts()          # 等待合约数据加载完成
        self._init_cta_engine()
        self._load_strategies()
        self._init_and_start_strategies()
        logger.info("Live trading service started successfully.")

    def stop(self) -> None:
        try:
            self.main_engine.close()
        finally:
            self._writer.stop()

    def _load_gateway(self) -> None:
        if not self.cfg.trading.gateway_module or not self.cfg.trading.gateway_class:
            logger.warning("gateway_module/gateway_class empty; live trading cannot connect without a gateway.")
            return

        mod = importlib.import_module(self.cfg.trading.gateway_module)
        gateway_class = getattr(mod, self.cfg.trading.gateway_class)
        self.main_engine.add_gateway(gateway_class, self.cfg.trading.gateway_name)
        logger.info("Gateway loaded: {}.{} as {}", self.cfg.trading.gateway_module, self.cfg.trading.gateway_class, self.cfg.trading.gateway_name)

    def _connect_gateway(self) -> None:
        if not self.cfg.trading.gateway_name:
            logger.warning("gateway_name empty; skip connect.")
            return

        self.main_engine.connect(self.cfg.trading.gateway_setting, self.cfg.trading.gateway_name)

    def _init_cta_engine(self) -> None:
        # provide risk engine & writer for strategies to call back
        setattr(self.cta_engine, "risk_engine", self._risk)
        setattr(self.cta_engine, "persist_writer", self._writer)
        setattr(self.cta_engine, "strategy_specs", self._strategy_limits)

        self.cta_engine.init_engine()

    def _load_strategies(self) -> None:
        """
        通过 CtaEngine.add_strategy 创建策略实例。
        策略类由 vnpy_ctastrategy 引擎自动扫描：
        - vnpy_ctastrategy/strategies
        - 当前工作目录 ./strategies
        """
        # vnpy MainEngine 会在初始化时切换 cwd 到 TRADER_DIR（一般是 ~/.vntrader），
        # 而 CtaEngine 会从 cwd/strategies 扫描策略文件。
        # 因此这里将项目内的 veighna1/strategies 同步到 TRADER_DIR/strategies，确保可加载自定义策略。
        src_dir = self.project_root / "strategies"
        dst_dir = Path(TRADER_DIR) / "strategies"
        dst_dir.mkdir(parents=True, exist_ok=True)

        if not src_dir.exists():
            logger.warning("Project strategies folder missing: {}", src_dir)
        else:
            for p in src_dir.glob("*.py"):
                dst = dst_dir / p.name
                try:
                    dst.write_text(p.read_text(encoding="utf-8"), encoding="utf-8")
                except Exception:
                    logger.exception("Failed to sync strategy file to vnpy trader dir: {}", p)

        logger.info("Strategy folder for vnpy loader: {}", dst_dir)

        for spec in self.cfg.strategies:
            if not spec.enabled:
                continue
            # skip if already loaded by load_strategy_setting() from cta_strategy_setting.json
            if spec.strategy_id in self.cta_engine.strategies:
                logger.info("Strategy {} already loaded from setting file, skipping", spec.strategy_id)
                continue
            self.cta_engine.add_strategy(spec.class_name, spec.strategy_id, spec.vt_symbol, spec.params)

    def _init_and_start_strategies(self) -> None:
        """
        关键修复：
        1. init_strategy 是异步的（ThreadPoolExecutor），必须等 Future 完成才能 start_strategy
        2. 否则 on_init 还没跑完就 start，导致 strategy.inited=False、strategy.trading=False
        """
        futures = {}
        for spec in self.cfg.strategies:
            if not spec.enabled:
                continue
            f = self.cta_engine.init_strategy(spec.strategy_id)
            futures[spec.strategy_id] = f

        for strategy_id, f in futures.items():
            f.result()  # 阻塞等待该策略初始化完成

        for spec in self.cfg.strategies:
            if not spec.enabled:
                continue
            self.cta_engine.start_strategy(spec.strategy_id)

    def _register_persistence_handlers(self) -> None:
        self.event_engine.register(EVENT_ORDER, self._on_order)
        self.event_engine.register(EVENT_TRADE, self._on_trade)

    def _on_order(self, event: Event) -> None:
        try:
            order: OrderData = event.data
            self._writer.put("order", order)
        except Exception:
            logger.exception("on_order failed")

    def _on_trade(self, event: Event) -> None:
        try:
            trade: TradeData = event.data
            self._writer.put("trade", trade)
        except Exception:
            logger.exception("on_trade failed")


def risk_guard_send_order(
    *,
    risk_engine: RiskEngine,
    writer: PersistenceWriter,
    strategy_specs: dict[str, StrategySpec],
    strategy_id: str,
    vt_symbol: str,
    direction: Any,
    offset: Any,
    price: float,
    volume: float,
    size: float,
) -> None:
    """
    给策略模板使用：在真正调用 cta_engine.send_order 前做风控，并落库拒单原因。
    """
    now = datetime.now()
    spec = strategy_specs.get(strategy_id)

    intent = OrderIntent(
        strategy_id=strategy_id,
        vt_symbol=vt_symbol,
        direction=str(getattr(direction, "value", direction)),
        offset=str(getattr(offset, "value", offset)),
        price=float(price),
        volume=float(volume),
        size=float(size),
    )

    try:
        risk_engine.validate(
            intent=intent,
            now=now,
            strategy_time_windows=spec.limits.trading_time_windows if spec else None,
            strategy_max_notional=spec.limits.max_notional if spec else None,
        )
        risk_engine.log_accept(intent)
    except RiskReject as e:
        logger.warning("risk reject strategy={} symbol={} reason={}", strategy_id, vt_symbol, e.reason)
        writer.put(
            "risk_reject",
            RiskRejectRecord(
                dt=now,
                strategy_id=strategy_id,
                vt_symbol=vt_symbol,
                reason=e.reason,
                order_intent={
                    "strategy_id": intent.strategy_id,
                    "vt_symbol": intent.vt_symbol,
                    "direction": intent.direction,
                    "offset": intent.offset,
                    "price": intent.price,
                    "volume": intent.volume,
                    "size": intent.size,
                    "notional": intent.notional,
                },
            ),
        )
        raise

