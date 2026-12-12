from __future__ import annotations

from abc import ABC, abstractmethod
from zoneinfo import ZoneInfo

import pandas as pd
import yfinance as yf

IST = ZoneInfo("Asia/Kolkata")


def resolve_indian_symbol(query: str, exchange: str = "NSE") -> str:
    """Resolve an Indian ticker or company name to a Yahoo Finance symbol."""
    value = query.strip()
    if not value:
        raise ValueError("Enter a share name or ticker symbol.")
    upper = value.upper()
    if upper.endswith((".NS", ".BO")):
        return upper
    suffix = ".NS" if exchange.upper() == "NSE" else ".BO"
    try:
        results = yf.Search(value, max_results=20, news_count=0, lists_count=0)
        quotes = getattr(results, "quotes", []) or []
        matches = [q.get("symbol", "") for q in quotes if q.get("quoteType") == "EQUITY"]
        matching_exchange = [symbol for symbol in matches if symbol.upper().endswith(suffix)]
        if matching_exchange:
            exact = next((s for s in matching_exchange if s.split(".")[0].upper() == upper), None)
            return exact or matching_exchange[0]
    except Exception:
        # A direct ticker remains usable when Yahoo's search endpoint is unavailable.
        pass
    if " " not in value and "." not in value:
        return upper + suffix
    raise ValueError(f"Could not find an {exchange.upper()} listing for '{value}'. Try its ticker, such as RELIANCE.")


class BrokerDataProvider(ABC):
    """Interface for replacing Yahoo data with a broker feed (Kite/Dhan)."""

    @abstractmethod
    def fetch_5m(self, symbol: str, period: str = "5d") -> pd.DataFrame:
        """Return timestamp-indexed OHLCV data with an IST-aware index."""


class YahooDataProvider(BrokerDataProvider):
    def fetch_5m(self, symbol: str, period: str = "5d") -> pd.DataFrame:
        frame = yf.Ticker(symbol).history(period=period, interval="5m", auto_adjust=False)
        if frame.empty:
            return frame
        frame = frame.rename(columns={c: c.lower() for c in frame.columns})
        idx = pd.DatetimeIndex(frame.index)
        frame.index = idx.tz_localize("UTC") if idx.tz is None else idx
        frame.index = frame.index.tz_convert(IST)
        return frame[["open", "high", "low", "close", "volume"]].dropna()

    def fetch_with_hourly(self, symbol: str, period: str = "5d") -> tuple[pd.DataFrame, pd.DataFrame]:
        bars = self.fetch_5m(symbol, period)
        if bars.empty:
            return bars, bars.copy()
        hourly = bars.resample("1h", origin="start_day", offset="15min", label="right", closed="right").agg(
            {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
        ).dropna(subset=["close"])
        hourly["ema_50"] = hourly["close"].ewm(span=50, adjust=False, min_periods=50).mean()
        return bars, hourly
