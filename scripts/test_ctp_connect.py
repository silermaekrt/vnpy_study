"""
CTP 连接测试脚本：连接成功后打印所有合约信息，确认合约数据是否正常。
用法：python scripts/test_ctp_connect.py
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._bootstrap import bootstrap_src_path
bootstrap_src_path()

from vnpy.event import EventEngine
from vnpy.trader.engine import MainEngine
from vnpy.trader.constant import Exchange
from vnpy.trader.object import SubscribeRequest
from vnpy_ctp import CtpGateway

CTP_CONFIG = {
    "用户名": "261486",
    "密码": "@Zjt841018",
    "经纪商代码": "9999",
    "交易服务器": "182.254.243.31:30001",
    "行情服务器": "182.254.243.31:30011",
    "产品名称": "simnow_client_test",
    "授权编码": "0000000000000000",
    "产品信息": ""
}


def main():
    print("=" * 60)
    print("CTP 连接测试")
    print("=" * 60)

    event_engine = EventEngine()
    main_engine = MainEngine(event_engine)
    main_engine.add_gateway(CtpGateway)

    gateway = main_engine.get_gateway("CTP")

    contract_count = [0]

    def on_contract(event):
        contract = event.data
        contract_count[0] += 1
        if contract_count[0] <= 10:
            print(f"  合约 {contract_count[0]}: {contract.symbol}.{contract.exchange.value} | {contract.name}")

    from vnpy.trader.event import EVENT_CONTRACT
    event_engine.register(EVENT_CONTRACT, on_contract)

    print("\n[1] 正在连接 CTP...")
    gateway.connect(CTP_CONFIG)

    print("[2] 等待登录和合约数据...")
    for i in range(30):
        contracts = main_engine.get_all_contracts()
        if contracts:
            print(f"    登录成功，已收到 {len(contracts)} 个合约")
            break
        time.sleep(1)
    else:
        print("    超时，未收到合约信息！")

    contracts = main_engine.get_all_contracts()
    print(f"\n[3] 共有 {len(contracts)} 个合约")
    print("\n  交易所分布：")
    exchanges = {}
    for c in contracts:
        exch = c.exchange.value
        exchanges[exch] = exchanges.get(exch, 0) + 1
    for exch, cnt in sorted(exchanges.items()):
        print(f"    {exch}: {cnt} 个")

    print("\n[4] 搜索 sc 开头的合约：")
    sc_contracts = [c for c in contracts if c.symbol.lower().startswith("sc")]
    if sc_contracts:
        for c in sc_contracts:
            print(f"    {c.symbol}.{c.exchange.value} | {c.name} | size={c.size} pricetick={c.pricetick}")
    else:
        print("    未找到以 sc 开头的合约！")

    print("\n[5] INE 交易所所有合约：")
    ine_contracts = [c for c in contracts if c.exchange == Exchange.INE]
    for c in ine_contracts[:20]:
        print(f"    {c.symbol}.{c.exchange.value} | {c.name}")
    if len(ine_contracts) > 20:
        print(f"    ... 还有 {len(ine_contracts) - 20} 个")

    print("\n[6] 测试订阅 sc2609.INE：")
    req = SubscribeRequest(symbol="sc2609", exchange=Exchange.INE)
    main_engine.subscribe(req, "CTP")
    contract = main_engine.get_contract("sc2609.INE")
    if contract:
        print(f"    get_contract: 找到 -> {contract.symbol}.{contract.exchange.value} | {contract.name}")
    else:
        print("    get_contract('sc2609.INE'): None (未找到!)")

    print("\n[7] 测试订阅 rb2505.SHFE：")
    req2 = SubscribeRequest(symbol="rb2505", exchange=Exchange.SHFE)
    main_engine.subscribe(req2, "CTP")
    contract2 = main_engine.get_contract("rb2505.SHFE")
    if contract2:
        print(f"    get_contract: 找到 -> {contract2.symbol}.{contract2.exchange.value}")
    else:
        print("    get_contract('rb2505.SHFE'): None (未找到)")

    print("\n" + "=" * 60)
    print("测试完成")
    print("=" * 60)

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        main_engine.close()


if __name__ == "__main__":
    main()
