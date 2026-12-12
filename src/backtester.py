from __future__ import annotations

from dataclasses import asdict
from datetime import time

import pandas as pd
from tabulate import tabulate

from .risk_manager import create_trade_plan
from .strategy import MomentumStrategy


def backtest(frame: pd.DataFrame, config: dict, use_ai: bool = False, analyst=None, hourly=None) -> dict:
    trading = config["trading"]
    strategy = MomentumStrategy(trading, config.get("indicators", {}), analyst, use_ai,
                                int(config.get("bedrock", {}).get("min_momentum_score", 75)))
    equity = float(trading.get("capital", 100000))
    peak, max_dd = equity, 0.0
    trades = []
    position = None
    square_off = time.fromisoformat(trading.get("square_off_time", "15:15"))
    for i in range(len(frame)):
        row = frame.iloc[i]
        ts = pd.Timestamp(row.name)
        local = ts.tz_localize("Asia/Kolkata") if ts.tzinfo is None else ts.tz_convert("Asia/Kolkata")
        if position:
            exit_price, reason = None, None
            if position["side"] == "LONG":
                if row.low <= position["stop_loss"]:
                    exit_price, reason = position["stop_loss"], "stop"
                elif row.high >= position["target"]:
                    exit_price, reason = position["target"], "target"
            else:
                if row.high >= position["stop_loss"]:
                    exit_price, reason = position["stop_loss"], "stop"
                elif row.low <= position["target"]:
                    exit_price, reason = position["target"], "target"
            if exit_price is None and local.time() >= square_off:
                exit_price, reason = float(row.close), "square_off"
            if exit_price is not None:
                sign = 1 if position["side"] == "LONG" else -1
                pnl = (exit_price - position["entry"]) * position["quantity"] * sign
                equity += pnl
                trades.append({**position, "exit_time": local, "exit_price": exit_price, "exit_reason": reason, "pnl": pnl, "equity": equity})
                position = None
                peak = max(peak, equity)
                max_dd = max(max_dd, (peak - equity) / peak if peak else 0)
        if position is None and local.time() < square_off and i > 0:
            hourly_ctx = None
            if hourly is not None and not hourly.empty:
                prior_hour = hourly.loc[hourly.index <= local]
                if not prior_hour.empty:
                    hrow = prior_hour.iloc[-1]
                    hourly_ctx = {"close": float(hrow.close), "ema_50": None if pd.isna(hrow.ema_50) else float(hrow.ema_50),
                                  "bias": "BULLISH" if pd.notna(hrow.ema_50) and hrow.close > hrow.ema_50 else "BEARISH"}
            side, verdict = strategy.signal(frame, i, hourly_ctx)
            if side:
                plan = create_trade_plan(side, float(row.close), float(row.low), float(row.high), float(row.get("atr", 0)),
                                         equity, float(trading.get("risk_per_trade_pct", 0.01)), float(trading.get("rr_ratio", 2)))
                if plan:
                    position = asdict(plan)
                    position["entry_time"] = local
        if position is not None and local.time() >= square_off:
            sign = 1 if position["side"] == "LONG" else -1
            pnl = (float(row.close) - position["entry"]) * position["quantity"] * sign
            equity += pnl
            trades.append({**position, "exit_time": local, "exit_price": float(row.close), "exit_reason": "square_off", "pnl": pnl, "equity": equity})
            position = None
            peak = max(peak, equity)
            max_dd = max(max_dd, (peak - equity) / peak if peak else 0)
    wins = [t["pnl"] for t in trades if t["pnl"] > 0]
    losses = [t["pnl"] for t in trades if t["pnl"] < 0]
    gross_loss = abs(sum(losses))
    result = {"trades": trades, "trade_count": len(trades), "win_rate": len(wins) / len(trades) if trades else 0.0,
              "profit_factor": sum(wins) / gross_loss if gross_loss else (float("inf") if wins else 0.0),
              "net_pnl": sum(t["pnl"] for t in trades), "max_drawdown": max_dd,
              "ai_skip_rate": strategy.ai_skips / strategy.ai_candidates if strategy.ai_candidates else 0.0,
              "ai_candidates": strategy.ai_candidates, "ai_skips": strategy.ai_skips}
    return result


def format_summary(result: dict) -> str:
    rows = [["Trades", result["trade_count"]], ["Win Rate", f"{result['win_rate']:.1%}"],
            ["Profit Factor", f"{result['profit_factor']:.2f}"], ["Net PnL", f"{result['net_pnl']:.2f}"],
            ["Max Drawdown", f"{result['max_drawdown']:.1%}"], ["AI Skip Rate", f"{result['ai_skip_rate']:.1%}"]]
    return tabulate(rows, headers=["Metric", "Value"], tablefmt="github")
