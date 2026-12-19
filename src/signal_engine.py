from __future__ import annotations

from dataclasses import dataclass
import math

import pandas as pd


@dataclass
class Setup:
    direction: str
    confluence_score: int
    entry_low: float | None
    entry_high: float | None
    target_low: float | None
    target_high: float | None
    stop_loss: float | None
    latest_price: float
    candle_time: pd.Timestamp
    reasons: list[str]


def analyze_setup(frame: pd.DataFrame, hourly: pd.DataFrame | None = None, rr_ratio: float = 2.0,
                  strategy: str = "Confluence") -> Setup:
    """Create a rule-based intraday setup from the latest fully formed candle."""
    if frame.empty:
        raise ValueError("No 5-minute price data was returned.")
    row = frame.iloc[-1]
    required = ["close", "low", "high", "atr", "ema_20", "ema_50", "rsi"]
    missing = [field for field in required if field not in frame.columns or pd.isna(row.get(field))]
    if missing:
        raise ValueError("Not enough recent candles to calculate indicators: " + ", ".join(missing))

    price = float(row.close)
    atr = float(row.atr)
    if not all(math.isfinite(v) for v in (price, atr)) or price <= 0 or atr <= 0:
        raise ValueError("The latest candle does not have a valid price and ATR.")

    bull = bear = available_points = 0
    bullish_reasons: list[str] = []
    bearish_reasons: list[str] = []
    if "vwap" in frame and pd.notna(row.get("vwap")):
        available_points += 20
        if row.close > row.vwap:
            bull += 20
            bullish_reasons.append("Price is above session VWAP")
        elif row.close < row.vwap:
            bear += 20
            bearish_reasons.append("Price is below session VWAP")
    available_points += 30
    if row.ema_20 > row.ema_50:
        bull += 20
        bullish_reasons.append("EMA 20 is above EMA 50")
    elif row.ema_20 < row.ema_50:
        bear += 20
        bearish_reasons.append("EMA 20 is below EMA 50")
    if row.close > row.ema_20:
        bull += 10
        bullish_reasons.append("Price is above EMA 20")
    elif row.close < row.ema_20:
        bear += 10
        bearish_reasons.append("Price is below EMA 20")

    rsi = float(row.rsi)
    available_points += 15
    if 52 <= rsi <= 70:
        bull += 15
        bullish_reasons.append(f"RSI supports upward momentum ({rsi:.0f})")
    elif rsi > 70:
        bull += 5
        bullish_reasons.append(f"RSI is elevated ({rsi:.0f})")
    elif 30 <= rsi <= 48:
        bear += 15
        bearish_reasons.append(f"RSI supports downward momentum ({rsi:.0f})")
    elif rsi < 30:
        bear += 5
        bearish_reasons.append(f"RSI is low ({rsi:.0f})")

    rel_volume = float(row.get("rel_volume", 0)) if pd.notna(row.get("rel_volume", 0)) else 0.0
    if rel_volume > 0:
        available_points += 15
    if rel_volume >= 1.4:
        if row.close >= row.open:
            bull += 15
            bullish_reasons.append("Volume is elevated on an up candle")
        elif row.close < row.open:
            bear += 15
            bearish_reasons.append("Volume is elevated on a down candle")
    elif rel_volume >= 1.0:
        bull += 5 if row.close >= row.open else 0
        bear += 5 if row.close < row.open else 0

    if hourly is not None and not hourly.empty and "ema_50" in hourly:
        prior = hourly.loc[hourly.index <= row.name]
        if not prior.empty:
            hourly_row = prior.iloc[-1]
            if pd.notna(hourly_row.ema_50):
                available_points += 20
                if hourly_row.close > hourly_row.ema_50:
                    bull += 20
                    bullish_reasons.append("Hourly trend is above its 50 EMA")
                elif hourly_row.close < hourly_row.ema_50:
                    bear += 20
                    bearish_reasons.append("Hourly trend is below its 50 EMA")

    bull_score = round(100 * bull / available_points) if available_points else 0
    bear_score = round(100 * bear / available_points) if available_points else 0
    if bull_score >= 60 and bull_score - bear_score >= 15:
        direction, score, reasons = "BULLISH", bull_score, bullish_reasons
        entry_low, entry_high = price - 0.15 * atr, price + 0.15 * atr
        stop = float(row.low) - 0.2 * atr
        risk = price - stop
        target = price + rr_ratio * risk
    elif bear_score >= 60 and bear_score - bull_score >= 15:
        direction, score, reasons = "BEARISH", bear_score, bearish_reasons
        entry_low, entry_high = price - 0.15 * atr, price + 0.15 * atr
        stop = float(row.high) + 0.2 * atr
        risk = stop - price
        target = price - rr_ratio * risk
    else:
        direction, score, reasons = "NEUTRAL", max(bull_score, bear_score), ["Indicators do not show a clear directional setup"]
        # Give the user useful conditional levels without presenting a neutral
        # market as an actionable long or short trade.
        recent = frame.tail(12)
        support = float(recent.low.min())
        resistance = float(recent.high.max())
        entry_low = max(0.01, support - 0.1 * atr)
        entry_high = support + 0.1 * atr
        target = resistance
        stop = None

    if direction != "NEUTRAL" and (not math.isfinite(risk) or risk <= 0 or target <= 0):
        direction, reasons = "NEUTRAL", ["The latest candle does not support a safe risk level"]
        entry_low = entry_high = target = stop = None

    # A setup is only shown when its selected playbook has a concrete trigger.
    if direction != "NEUTRAL" and strategy != "Confluence":
        local = frame.index.tz_convert("Asia/Kolkata") if frame.index.tz is not None else frame.index
        today_mask = pd.Index(local.date) == local[-1].date()
        today = frame.loc[today_mask]
        triggered = False
        if strategy == "Opening-range breakout" and len(today) >= 4:
            opening_minutes = local.hour * 60 + local.minute
            opening = today.loc[(opening_minutes >= 555) & (opening_minutes < 570)]
            if len(opening) >= 2:
                opening_high, opening_low = float(opening.high.max()), float(opening.low.min())
                triggered = (price > opening_high if direction == "BULLISH" else price < opening_low)
        elif strategy == "VWAP pullback / reclaim" and "vwap" in frame:
            previous = frame.iloc[-2] if len(frame) > 1 else row
            triggered = bool(
                (direction == "BULLISH" and price > row.vwap and previous.close <= previous.vwap)
                or (direction == "BEARISH" and price < row.vwap and previous.close >= previous.vwap)
            )
        elif strategy == "Trend continuation":
            triggered = bool(
                (direction == "BULLISH" and row.close > row.ema_20 > row.ema_50)
                or (direction == "BEARISH" and row.close < row.ema_20 < row.ema_50)
            )
        if not triggered:
            direction = "NEUTRAL"
            reasons = [f"No {strategy.lower()} trigger on the latest completed candle; wait."]
            entry_low = entry_high = target = stop = None
    return Setup(
        direction=direction,
        confluence_score=int(score),
        entry_low=entry_low,
        entry_high=entry_high,
        target_low=None if target is None else target - 0.1 * atr,
        target_high=None if target is None else target + 0.1 * atr,
        stop_loss=stop,
        latest_price=price,
        candle_time=pd.Timestamp(row.name),
        reasons=reasons,
    )
