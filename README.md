# VeighNa1 — 生产级量化交易工程骨架

基于 `vnpy==4.3.0` 与 `vnpy_ctastrategy==1.4.1`，提供可维护、可扩展、可持久化（MySQL）的策略自动化交易工程骨架。

---

## 功能总览

| 功能 | 说明 | 入口脚本 |
|------|------|---------|
| 实盘交易 | 连接 CTP 实时行情，自动执行策略信号 | `scripts/run_live.py` |
| 回测 | 基于 MySQL 历史 K 线重放策略，输出统计和图表 | `scripts/run_backtest.py` |
| 风险引擎 | 合约白名单 / 交易时段 / 仓位限额 / 频率限制 | 自动接入 |
| 数据持久化 | 订单 / 成交 / K 线 / 策略状态 / 拒单全量落库 | 自动接入 |
| K 线图表 | 回测结果导出为 Plotly HTML（含买卖点标记） | 回测后自动生成 |
| 数据库初始化 | 创建所有表结构 | `scripts/init_db.py` |
| 模拟数据生成 | 为演示生成合成 K 线 | `scripts/generate_sample_bars.py` |
| CTP 连接测试 | 探测 CTP 登录、合约订阅是否正常 | `scripts/test_ctp_connect.py` |

---

## 目录结构

```
veighna1/
├── config/
│   ├── app.yaml              # 实盘配置（网关/CTP参数、策略实例、风控规则）
│   └── backtest.yaml         # 回测配置（策略/参数、回测区间、手续费滑点）
├── scripts/
│   ├── run_live.py           # 实盘入口
│   ├── run_backtest.py       # 回测入口
│   ├── init_db.py            # 建库入口
│   ├── generate_sample_bars.py # 生成演示用合成K线
│   └── test_ctp_connect.py   # CTP连接探测
├── strategies/
│   ├── double_ma_strategy.py  # 双均线策略（回测版 + 实盘版）
│   └── risk_managed_template.py # 风险托管模板（拦截所有下单请求）
└── src/veighna1_trader/
    ├── core/
    │   ├── live_service.py    # 实盘服务主控（启动流程编排）
    │   ├── settings.py        # YAML → Pydantic 配置模型
    │   ├── logging.py         # Loguru 日志配置（文件轮转）
    │   └── strategy_loader.py  # 动态导入策略类
    ├── risk/
    │   └── engine.py          # 风险引擎（四重风控检查）
    ├── persistence/
    │   ├── models.py          # 5张数据库表（ORM定义）
    │   ├── db.py              # MySQL 连接池 / session 工厂
    │   └── writer.py          # 独立写库线程（Queue 解耦）
    ├── execution/
    │   └── order_router.py    # 下单路由（tenacity 重试封装）
    └── charts/
        └── kline.py           # Plotly K线图导出（HTML）
```

---

## 快速开始

### 1. 安装依赖

```bash
cd d:\program\veighna\veighna1
pip install -r requirements.txt
```

### 2. 初始化数据库

首次使用或换库时执行，创建所有表结构：

```bash
python scripts/init_db.py --config config/app.yaml
```

**作用：** 调用 `Base.metadata.create_all(engine)` 在 MySQL 中创建 `bars` / `orders` / `trades` / `strategy_state` / `risk_rejects` 五张表（已存在则跳过）。

### 3. 配置 MySQL 连接

在 `config/app.yaml` 中修改 `mysql` 节点：

```yaml
mysql:
  host: localhost
  port: 3306
  user: root
  password: "zjt123456"
  database: vnpy    # 需提前手动创建
```

### 4. 启动实盘交易

```bash
python scripts/run_live.py --config config/app.yaml
```

### 5. 运行回测

```bash
python scripts/run_backtest.py --config config/backtest.yaml
```

---

## 核心功能详解

---

### 1. 实盘交易（run_live.py）

#### 作用
连接 CTP 交易 + 行情服务器，接收实时 Tick，聚合为 1 分钟 K 线，策略自动报单，全量数据落库。

#### 启动流程

```
run_live.py
  └─ LiveTradingService(cfg).start()
       ├─ PersistenceWriter.start()             # 写库线程就绪
       ├─ 注册 EVENT_ORDER/TRADE/TICK 事件
       ├─ 加载网关（CtpGateway）
       ├─ 连接 CTP（交易 + 行情服务器）
       ├─ 初始化 CtaEngine（注入风控 + 写库组件）
       ├─ 等待合约数据到达（最多30s，防止竞态）
       ├─ 加载策略实例
       ├─ init_strategy（阻塞等初始化完成）
       └─ start_strategy（开始接收行情）
```

#### 运行时数据流

```
CTP Tick 到达
  → on_tick(tick)
  → BarGenerator.update_tick(tick)     # 聚合成 1m K线
  → on_window_bar(bar)
       → _save_bar_to_db(bar)          # 写入 MySQL
       → am.update_bar(bar)           # ArrayManager 缓存
       → bar_count++
       → _check_warmup_complete()     # warmup 完成后激活
       → _generate_signal(bar)         # 计算双均线信号
            → self.buy/sell()         # 下单
                 → RiskManagedCtaTemplate.send_order()
                      → RiskEngine.validate()   # 验证通过才发单
                      → cta_engine.send_order()
                      → CTP ReqOrderInsert()
  → on_trade(trade)                   # 成交回报
       → writer.put("trade", trade)
       → writer.put("strategy_state", snapshot)
```

#### 预期日志示例

```
2026-04-27 11:17:00.100 | INFO | Gateway loaded: vnpy_ctp.gateway.CtpGateway as CTP
2026-04-27 11:17:00.200 | INFO | 连接登录 -> CTP
2026-04-27 11:17:00.600 | INFO | 交易服务器连接成功
2026-04-27 11:17:00.700 | INFO | 行情服务器连接成功
2026-04-27 11:17:01.200 | INFO | 已收到 530 个合约，继续启动
2026-04-27 11:17:01.400 | INFO | demo_double_ma_live 开始执行初始化
2026-04-27 11:17:01.500 | INFO | [demo_double_ma_live] 从DB加载K线共 86 根
2026-04-27 11:17:01.700 | INFO | [demo_double_ma_live] ArrayManager inited=True, count=86
2026-04-27 11:17:02.000 | INFO | Live trading service started successfully.
2026-04-27 11:17:30.000 | INFO | [demo_double_ma_live] CTP_TD交易: 买入开仓 1 手 sc2609 @ 580.6
```

#### 停止交易

在运行终端按 `Ctrl+C`，触发 `KeyboardInterrupt`，调用 `svc.stop()`：
1. 关闭 MainEngine（撤掉所有挂单、断开 CTP 连接）
2. 等待写库线程优雅退出（最多 5s）

---

### 2. 回测（run_backtest.py）

#### 作用
从 MySQL 历史 K 线重放策略，逐根 K 线模拟交易，统计绩效指标，输出 HTML 图表。

#### 用法

```bash
python scripts/run_backtest.py --config config/backtest.yaml
```

#### 回测配置说明（backtest.yaml）

```yaml
strategies:
  - strategy_id: demo_double_ma_backtest   # 策略实例名（唯一）
    class_name: BacktestDoubleMaStrategy   # 策略类名（从 strategies/ 目录导入）
    vt_symbol: "sc2609.INE"               # 合约
    enabled: true
    params:
      fast_window: 5      # 快线周期（K线根数）
      slow_window: 20     # 慢线周期
      trade_size: 1       # 每次交易手数

backtest:
  start: "2026-04-20"    # 回测开始日期
  end: "2026-04-28"      # 回测结束日期
  rate: 0.0003           # 手续费率（万分之三）
  slippage: 1            # 滑点（跳），成交价额外加减的跳数
  size: 10               # 合约乘数
  pricetick: 1           # 价格跳动
  capital: 100000        # 初始资金
  output_dir: ./output/backtest   # HTML图表输出目录
```

#### 回测输出

| 输出 | 位置 | 说明 |
|------|------|------|
| 绩效统计 | 终端日志 | 收益率、夏普、最大回撤、盈亏比等 |
| K 线图表 | `output/backtest/*.html` | Plotly 蜡烛图，叠加买卖点标记 |

#### K 线图标记含义

- **绿色三角 ↑** — 买入开仓（buy）
- **红色三角 ↓** — 卖出平仓（sell）
- 鼠标悬停查看每根 K 线详情

#### 绩效指标解读

| 指标 | 说明 |
|------|------|
| `total_return` | 总收益率 = 期末/期初 - 1 |
| `annual_return` | 年化收益率 |
| `max_drawdown` | 最大回撤金额 |
| `max_ddpercent` | 最大回撤比例（%） |
| `sharpe_ratio` | 夏普比率（>1.0 可接受，>2.0 优秀） |
| `total_trade_count` | 总交易次数 |
| `total_commission` | 总手续费 |
| `total_slippage` | 总滑点损耗 |

---

### 3. 风险引擎（RiskEngine）

#### 作用
在每笔下单前进行四重风控检查，拒单写入 `risk_rejects` 表，全程不阻塞主线程。

#### 四重风控

| 检查 | 说明 | 配置字段 |
|------|------|---------|
| **合约白名单** | 仅允许配置的合约交易 | `trading.contract_allowlist` |
| **交易时段** | 当前时间须在允许的交易时段内 | `trading.trading_time_windows` |
| **仓位限额** | 单笔 + 组合名义金额不超过上限 | `risk.max_notional` / `risk.max_order_notional` |
| **频率限制** | 每策略每合约每分钟下单不超过上限 | `risk.max_orders_per_minute` |

#### 配置示例

```yaml
# 全局风控
risk:
  max_notional: 200000         # 组合最大名义金额
  max_order_notional: 50000    # 单笔最大名义金额
  max_orders_per_minute: 20    # 每分钟最多20笔

trading:
  contract_allowlist: []        # 空=不限；填 ["sc2609.INE"]=仅此合约
  trading_time_windows:         # 允许的交易时段
    - start: "09:00:00"
      end: "11:30:00"
    - start: "13:30:00"
      end: "15:00:00"

# 策略级别（覆盖全局）
strategies:
  - strategy_id: demo_double_ma_live
    limits:
      max_notional: 50000       # 该策略单独限制5万
      trading_time_windows:      # 该策略时段可单独配置
        - start: "09:00:00"
          end: "15:00:00"
```

#### 拒单落库

每次风控拒绝都会生成一条 `risk_rejects` 记录，包含：
- 拒单时间（微秒精度）
- 策略 ID / 合约
- 拒绝原因（文字描述）
- 完整下单意图（JSON，含价格/数量/方向/名义金额）

可用于事后分析：哪些信号被风控拦截了？是否需要调整参数？

---

### 4. 数据持久化（PersistenceWriter）

#### 作用
独立后台线程消费事件队列，将数据批量写入 MySQL，避免数据库 I/O 阻塞行情处理主线程。

#### 架构

```
行情线程/策略线程
     │  writer.put(kind, data)   非阻塞，Queue.put_nowait()
     ▼
Queue（容量 50000）
     │  后台写库线程（daemon）
     ▼
MySQL（五张表）
```

#### 落库数据类型

| kind | 写入表 | 数据来源 |
|------|--------|---------|
| `bar` | `bars` | 每分钟 K 线（聚合后） |
| `order` | `orders` | 每笔订单（submitted/filled/cancelled...） |
| `trade` | `trades` | 每笔成交 |
| `risk_reject` | `risk_rejects` | 风控拒绝的订单意图 |
| `strategy_state` | `strategy_state` | 每次成交后的策略快照 |

#### 防重机制

- `bars` 表：`UNIQUE(vt_symbol, interval, dt, source)` — 重复 K 线自动忽略
- `orders` 表：`UNIQUE(vt_orderid)` — 重复订单自动忽略
- `trades` 表：`UNIQUE(vt_tradeid)` — 重复成交自动忽略
- `strategy_state` 表：`UNIQUE(strategy_id)` — upsert（不存在则插入，存在则更新）

#### 数据库重启恢复

订单/成交表有完整记录，重启后 `LiveTradingService` 以数据库状态为准恢复策略仓位。

---

### 5. K 线图表（export_kline_html）

#### 作用
将回测或实盘的 K 线数据和交易记录渲染为可交互的 Plotly HTML 图表。

#### 用法（自动调用，无需手动）

```python
from src.veighna1_trader.charts.kline import export_kline_html

export_kline_html(
    bars=bt.history_data,           # K 线列表（回测引擎的 history_data）
    trades=bt.trades.values(),      # 成交记录列表
    title="[回测] 双均线 sc2609.INE",
    out_html="output/backtest/result.html",
)
```

#### 输出

- 蜡烛图（K 线 OHLC）
- 绿色三角 ↑：买入点
- 红色三角 ↓：卖出点
- 支持鼠标缩放、平移、悬停查看数据

---

### 6. 数据库初始化（init_db.py）

#### 作用
使用 SQLAlchemy ORM 在 MySQL 中创建五张表（已存在则跳过）。

#### 用法

```bash
python scripts/init_db.py --config config/app.yaml
```

**注意：** `LiveTradingService` 启动时也会自动调用此步骤，正常启动时无需单独执行。

---

### 7. 合成数据生成（generate_sample_bars.py）

#### 作用
生成随机游走模拟 K 线，写入 MySQL，供没有历史数据时演示回测用。

#### 用法

```bash
python scripts/generate_sample_bars.py
```

#### 生成逻辑

- 覆盖过去 5 个交易日（跳过周末）
- 每天 3 个交易时段：09:00~10:15 / 10:30~11:30 / 13:30~14:30
- 价格随机游走，基准 580，范围 570~600
- 每根 K 线含 open/high/low/close/volume

#### 用途
**仅供演示**。实盘回测请接入真实历史数据（天勤/tqsdk、通达信数据服务、RQData 等）。

---

### 8. CTP 连接测试（test_ctp_connect.py）

#### 作用
探测 CTP 登录是否成功、合约数据是否正常到达、订阅是否生效。

#### 用法

```bash
python scripts/test_ctp_connect.py
```

#### 检查内容

| 步骤 | 说明 |
|------|------|
| 连接登录 | 连接 CTP 服务器并登录 |
| 合约数量 | 显示已收到多少个合约 |
| 交易所分布 | 各交易所合约数量 |
| sc 合约搜索 | 查找以 sc 开头的合约 |
| INE 全量 | INE 交易所所有合约 |
| 订阅测试 | 尝试订阅 sc2609.INE / rb2505.SHFE |

#### 用途
启动实盘前先用此脚本确认网络/账号/授权码正常。

---

## 数据库表结构

### bars — K 线表
```sql
bars(vt_symbol, interval, dt, open, high, low, close, volume, source)
  UNIQUE(vt_symbol, interval, dt, source)
  INDEX ix_bars_symbol_dt (vt_symbol, dt)
```

### orders — 订单表
```sql
orders(vt_orderid, vt_symbol, gateway_name, direction, offset, type,
       status, price, volume, traded, dt, strategy_id, extra)
  UNIQUE(vt_orderid)
  INDEX ix_orders_symbol_dt / ix_orders_strategy
```

### trades — 成交表
```sql
trades(vt_tradeid, vt_orderid, vt_symbol, gateway_name, direction, offset,
       price, volume, dt, strategy_id, extra)
  UNIQUE(vt_tradeid)
  INDEX ix_trades_symbol_dt / ix_trades_strategy
```

### strategy_state — 策略状态快照表
```sql
strategy_state(strategy_id, vt_symbol, updated_at, state: JSON)
  UNIQUE(strategy_id) — upsert 模式
```

### risk_rejects — 风控拒单表
```sql
risk_rejects(dt, strategy_id, vt_symbol, reason, order_intent: JSON)
  INDEX ix_risk_rejects_symbol_dt / ix_risk_rejects_strategy
```

---

## 策略信号逻辑

两套策略（回测版 + 实盘版）共享同一信号逻辑：

```
K 线到来
  → ArrayManager.update_bar(bar)
  → bar_count++
  → warmup 检查（需 >= max(fast_window, slow_window, 20) 才激活）
  → trading_active = True
  → _generate_signal():
       fast_ma = am.sma(fast_window)    # 5
       slow_ma = am.sma(slow_window)    # 20
       if fast > slow AND pos <= 0:
            buy(close_price, trade_size)     # 金叉 → 多头入场
       elif fast < slow AND pos > 0:
            sell(close_price, abs(pos))       # 死叉 → 多头离场
```

---

## 配置说明（app.yaml 全字段）

| 节点 | 字段 | 类型 | 说明 |
|------|------|------|------|
| `env` | — | str | 环境标识（dev/prod） |
| `logging.level` | — | str | 日志级别 DEBUG/INFO/WARNING |
| `logging.dir` | — | Path | 日志文件目录 |
| `mysql.*` | host/port/user/password/database/charset | — | MySQL 连接参数 |
| `trading.gateway_module` | — | str | 网关模块路径，如 `vnpy_ctp.gateway` |
| `trading.gateway_class` | — | str | 网关类名，如 `CtpGateway` |
| `trading.gateway_name` | — | str | 网关注册名，如 `CTP` |
| `trading.gateway_setting` | — | dict | CTP 连接参数（用户名/密码/服务器等） |
| `trading.contract_allowlist` | — | list | 允许交易的合约列表，空=不限 |
| `trading.trading_time_windows` | start/end | — | 全局允许交易时段 |
| `risk.max_notional` | — | float | 组合最大名义金额 |
| `risk.max_order_notional` | — | float | 单笔最大名义金额 |
| `risk.max_orders_per_minute` | — | int | 每分钟下单频率上限 |
| `strategies[].strategy_id` | — | str | 策略实例唯一标识 |
| `strategies[].class_name` | — | str | 策略类名 |
| `strategies[].vt_symbol` | — | str | 交易合约，如 `sc2609.INE` |
| `strategies[].enabled` | — | bool | 是否启用 |
| `strategies[].params.*` | — | — | 策略参数（fast_window/slow_window/trade_size） |
| `strategies[].limits.*` | — | — | 策略级别风控覆盖 |
| `backtest.*` | start/end/rate/slippage/size/pricetick/capital/output_dir | — | 回测参数 |

---

## 重要说明

- **交易有风险**：本项目提供工程骨架与参考实现，必须在模拟盘充分验证后再实盘。
- **合成数据仅供演示**：实盘请接入天勤、通达信数据服务或 RQData 等真实数据源。
- **幂等与恢复**：订单/成交表有唯一键约束，重启后以数据库状态为准恢复。
- **两套策略互不干扰**：`BacktestDoubleMaStrategy` 和 `LiveDoubleMaStrategy` 完全独立，可同时存在、分别修改。
- **日志目录**：日志默认写入 `./output/logs/`，按日期轮转（10MB / 14天保留）。
