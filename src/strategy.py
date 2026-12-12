from __future__ import annotations

from datetime import time

import pandas as pd

from .models import MomentumVerdict


def in_active_window(timestamp, windows) -> bool:
    ts = pd.Timestamp(timestamp)
    if ts.tzinfo is None:
        ts = ts.tz_localize("Asia/Kolkata")
    else:
        ts = ts.tz_convert("Asia/Kolkata")
    current = ts.time()
    return any(time.fromisoformat(start) <= current <= time.fromisoformat(end) for start, end in windows)


class MomentumStrategy:
    def __init__(self, trading_config: dict, indicators_config: dict, bedrock_analyst=None, use_ai: bool = False, min_momentum_score: int = 75):
        self.trading = trading_config
        self.indicators = indicators_config
        self.analyst = bedrock_analyst
        self.use_ai = use_ai
        self.min_momentum_score = min_momentum_score
        self.ai_candidates = 0
        self.ai_skips = 0

    def candidate_side(self, row, previous=None) -> str | None:
        if not in_active_window(row.name, self.trading.get("active_windows", [])):
            return None
        bullish = row.close > row.open
        bearish = row.close < row.open
        vol_ok = row.get("rel_volume", 0) >= self.indicators.get("vol_spike_mult", 1.4)
        levels = ["vwap"] + [f"ema_{p}" for p in self.indicators.get("ema_periods", [20, 50, 100]) if p <= 100]
        reclaim_long = reclaim_short = False
        if previous is not None:
            for level in levels:
                before, now = previous.get(level), row.get(level)
                if pd.notna(before) and pd.notna(now):
                    reclaim_long |= previous.close <= before and row.close > now
                    reclaim_short |= previous.close >= before and row.close < now
        long_trap = row.get("lower_wick_ratio", 0) >= 0.55 and bullish
        short_trap = row.get("upper_wick_ratio", 0) >= 0.55 and bearish
        if reclaim_long and vol_ok or long_trap:
            return "LONG"
        if reclaim_short and vol_ok or short_trap:
            return "SHORT"
        return None

    def signal(self, frame: pd.DataFrame, position: int, hourly_context=None) -> tuple[str | None, MomentumVerdict | None]:
        row = frame.iloc[position]
        previous = frame.iloc[position - 1] if position > 0 else None
        side = self.candidate_side(row, previous)
        if side is None:
            return None, None
        if self.use_ai and self.analyst:
            self.ai_candidates += 1
            verdict = self.analyst.analyze(self.trading.get("symbol", "NHPC.NS"), frame.iloc[:position + 1], hourly_context)
            expected = "ENTER_LONG" if side == "LONG" else "ENTER_SHORT"
            if verdict.action != expected or verdict.momentum_score < self.min_momentum_score:
                self.ai_skips += 1
                return None, verdict
            return side, verdict
        return side, None
