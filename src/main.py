from __future__ import annotations

import argparse
import logging
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import yaml
from dotenv import load_dotenv

from .backtester import backtest, format_summary
from .bedrock_analyst import BedrockMomentumAnalyst
from .data_loader import YahooDataProvider
from .indicators import add_indicators
from .strategy import MomentumStrategy

IST = ZoneInfo("Asia/Kolkata")


def load_config(path="config.yaml"):
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def run_backtest(args):
    config = load_config()
    config["trading"]["symbol"] = args.symbol
    provider = YahooDataProvider()
    bars, hourly = provider.fetch_with_hourly(args.symbol, f"{args.days}d")
    if bars.empty:
        raise SystemExit(f"No market data returned for {args.symbol}")
    frame = add_indicators(bars, config["indicators"])
    analyst = BedrockMomentumAnalyst(config["bedrock"]) if args.use_ai and config["bedrock"].get("enabled", True) else None
    print(format_summary(backtest(frame, config, args.use_ai, analyst, hourly)))


def run_live(args):
    config = load_config()
    config["trading"]["symbol"] = args.symbol
    provider = YahooDataProvider()
    analyst = BedrockMomentumAnalyst(config["bedrock"]) if config["bedrock"].get("enabled", True) else None
    strategy = MomentumStrategy(config["trading"], config["indicators"], analyst, use_ai=analyst is not None,
                                min_momentum_score=int(config["bedrock"].get("min_momentum_score", 75)))
    last_seen = None
    print(f"Scanning {args.symbol}; waiting for each completed 5-minute candle (Ctrl+C to stop).")
    while True:
        try:
            bars, hourly = provider.fetch_with_hourly(args.symbol, "5d")
            if not bars.empty:
                frame = add_indicators(bars, config["indicators"])
                # Use only completed candles; the newest Yahoo bar may still be forming.
                closed = frame.iloc[:-1]
                if len(closed) and closed.index[-1] != last_seen:
                    last_seen = closed.index[-1]
                    hrow = hourly.loc[hourly.index <= last_seen].tail(1)
                    ctx = None if hrow.empty else {"close": float(hrow.close.iloc[-1]), "ema_50": float(hrow.ema_50.iloc[-1]) if pd.notna(hrow.ema_50.iloc[-1]) else None}
                    side, verdict = strategy.signal(closed, len(closed) - 1, ctx)
                    if side or verdict:
                        print({"timestamp": str(last_seen), "symbol": args.symbol, "signal": side or "SKIP",
                               "ai_action": verdict.action if verdict else None, "ai_score": verdict.momentum_score if verdict else None,
                               "reasoning": verdict.reasoning if verdict else None})
            time.sleep(30)
        except KeyboardInterrupt:
            break
        except Exception as exc:
            logging.warning("Scanner poll failed: %s", exc)
            time.sleep(30)


def main():
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="NSE intraday momentum scanner and backtester")
    subs = parser.add_subparsers(dest="mode", required=True)
    bt = subs.add_parser("backtest")
    bt.add_argument("--symbol", default="NHPC.NS")
    bt.add_argument("--days", type=int, default=30)
    bt.add_argument("--use-ai", action="store_true")
    bt.add_argument("--quant-only", action="store_true", help="Run the quant filter without Bedrock")
    live = subs.add_parser("live")
    live.add_argument("--symbol", default="NHPC.NS")
    args = parser.parse_args()
    if args.mode == "backtest":
        args.use_ai = bool(args.use_ai and not args.quant_only)
        run_backtest(args)
    else:
        run_live(args)


if __name__ == "__main__":
    main()
