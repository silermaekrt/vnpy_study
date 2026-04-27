from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import pandas as pd
import plotly.graph_objects as go


@dataclass(frozen=True)
class KlineExport:
    html_path: Path


def export_kline_html(
    *,
    bars: Iterable,
    trades: Iterable,
    title: str,
    out_html: str | Path,
) -> KlineExport:
    out = Path(out_html)
    out.parent.mkdir(parents=True, exist_ok=True)

    bar_rows = []
    for b in bars:
        bar_rows.append(
            {
                "datetime": getattr(b, "datetime", None),
                "open": getattr(b, "open_price", 0),
                "high": getattr(b, "high_price", 0),
                "low": getattr(b, "low_price", 0),
                "close": getattr(b, "close_price", 0),
                "volume": getattr(b, "volume", 0),
            }
        )
    df = pd.DataFrame(bar_rows).dropna(subset=["datetime"])
    if df.empty:
        raise ValueError("no bars for kline export")

    df = df.sort_values("datetime")

    fig = go.Figure()
    fig.add_trace(
        go.Candlestick(
            x=df["datetime"],
            open=df["open"],
            high=df["high"],
            low=df["low"],
            close=df["close"],
            name="K",
        )
    )

    # trade markers
    trade_rows = []
    for t in trades:
        dt = getattr(t, "datetime", None)
        if not dt:
            continue
        direction = getattr(getattr(t, "direction", None), "value", "") or ""
        trade_rows.append(
            {
                "datetime": dt,
                "price": getattr(t, "price", 0),
                "direction": str(direction),
            }
        )

    if trade_rows:
        tdf = pd.DataFrame(trade_rows).sort_values("datetime")
        buy = tdf[tdf["direction"].astype(str).str.contains("多")]
        sell = tdf[tdf["direction"].astype(str).str.contains("空")]

        if not buy.empty:
            fig.add_trace(
                go.Scatter(
                    x=buy["datetime"],
                    y=buy["price"],
                    mode="markers",
                    marker=dict(symbol="triangle-up", size=10, color="#2ecc71"),
                    name="Buy",
                )
            )
        if not sell.empty:
            fig.add_trace(
                go.Scatter(
                    x=sell["datetime"],
                    y=sell["price"],
                    mode="markers",
                    marker=dict(symbol="triangle-down", size=10, color="#e74c3c"),
                    name="Sell",
                )
            )

    fig.update_layout(
        title=title,
        xaxis_rangeslider_visible=False,
        template="plotly_white",
        height=720,
    )
    fig.write_html(str(out), include_plotlyjs="cdn")
    return KlineExport(html_path=out)

