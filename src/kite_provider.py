"""Read-only market-data adapter for Zerodha Kite Connect.

This module deliberately exposes no order-placement methods. Keep API credentials
in Streamlit secrets or environment variables; never put them in source control.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd
import requests
from kiteconnect import KiteConnect
from kiteconnect.exceptions import PermissionException, TokenException

IST = ZoneInfo("Asia/Kolkata")
INTERVALS = {"5m": "5minute", "15m": "15minute", "1h": "60minute", "1D": "day"}
PERIOD_DAYS = {"30d": 30, "60d": 60, "2y": 730, "5y": 1825}
INDEX_NAMES = {
    "NIFTY": "NIFTY 50",
    "NIFTY 50": "NIFTY 50",
    "NIFTY50": "NIFTY 50",
    "BANKNIFTY": "NIFTY BANK",
    "BANK NIFTY": "NIFTY BANK",
    "NIFTY BANK": "NIFTY BANK",
}


class KiteConfigurationError(RuntimeError):
    """Raised when local Kite Connect credentials are missing or invalid."""


class KiteMarketDataProvider:
    """Read-only Kite instrument, quote, and historical-candle access."""

    def __init__(self, api_key: str, access_token: str, client: Any | None = None):
        if not api_key or not access_token:
            raise KiteConfigurationError("Set kite.api_key and kite.access_token in .streamlit/secrets.toml.")
        self.client = client or KiteConnect(api_key=api_key)
        self.client.set_access_token(access_token)

    def check_session(self) -> dict:
        try:
            return self.client.profile()
        except TokenException as exc:
            raise KiteConfigurationError(
                "Kite rejected this API key/access token pair. Generate a fresh access token today and confirm it belongs to this API key."
            ) from exc
        except PermissionException as exc:
            raise KiteConfigurationError(
                "This Kite app does not have permission for this API. Check that the app and market-data subscription are active."
            ) from exc
        except (requests.exceptions.RequestException, TimeoutError, ConnectionError) as exc:
            raise KiteConfigurationError(
                "Could not connect to api.kite.trade. Check internet access, VPN, proxy, or firewall, then retry."
            ) from exc
        except Exception as exc:
            raise KiteConfigurationError(
                f"Kite profile check failed ({type(exc).__name__}). Check the Kite API status and retry."
            ) from exc

    def instruments(self, exchange: str | None = None) -> pd.DataFrame:
        """Return the current instrument master; cache it once per trading day."""
        rows = self.client.instruments(exchange) if exchange else self.client.instruments()
        frame = pd.DataFrame(rows)
        if frame.empty:
            raise ValueError("Kite returned an empty instrument master.")
        if "expiry" in frame:
            frame["expiry"] = pd.to_datetime(frame["expiry"], errors="coerce").dt.date
        for field in ("instrument_token", "lot_size", "strike", "tick_size"):
            if field in frame:
                frame[field] = pd.to_numeric(frame[field], errors="coerce")
        return frame

    def find_equity(self, instruments: pd.DataFrame, query: str, exchange: str = "NSE") -> dict:
        text = query.strip().upper()
        if not text:
            raise ValueError("Enter an equity ticker or company name.")
        rows = instruments.loc[
            instruments["exchange"].eq(exchange)
            & instruments["instrument_type"].eq("EQ")
        ]
        exact = rows.loc[rows["tradingsymbol"].str.upper().eq(text)]
        if exact.empty:
            exact = rows.loc[rows["name"].fillna("").str.upper().eq(text)]
        if exact.empty:
            partial = rows.loc[
                rows["tradingsymbol"].str.upper().str.contains(text, regex=False)
                | rows["name"].fillna("").str.upper().str.contains(text, regex=False)
            ]
            if len(partial) == 1:
                exact = partial
        if len(exact) != 1:
            raise ValueError(f"Could not uniquely resolve '{query}' as an {exchange} equity ticker.")
        return exact.iloc[0].to_dict()

    def find_index(self, instruments: pd.DataFrame, query: str) -> dict:
        name = INDEX_NAMES.get(query.strip().upper(), query.strip().upper())
        rows = instruments.loc[
            instruments["segment"].astype(str).str.contains("INDICES", case=False, na=False)
            & instruments["tradingsymbol"].str.upper().eq(name)
        ]
        if rows.empty:
            rows = instruments.loc[
                instruments["name"].fillna("").str.upper().eq(name)
                & instruments["segment"].astype(str).str.contains("INDICES", case=False, na=False)
            ]
        if rows.empty:
            raise ValueError(f"Kite's NSE instrument master has no index matching '{query}'.")
        return rows.iloc[0].to_dict()

    def derivative_contracts(
        self,
        instruments: pd.DataFrame,
        underlying: str,
        kind: str,
        expiry: date | None = None,
    ) -> pd.DataFrame:
        """List live NIFTY-family futures/options; caller chooses expiry/strike/right."""
        base = INDEX_NAMES.get(underlying.strip().upper(), underlying.strip().upper())
        prefixes = {"NIFTY 50": "NIFTY", "NIFTY BANK": "BANKNIFTY"}
        prefix = prefixes.get(base, base.replace(" ", ""))
        expected_type = {"future": "FUT", "call": "CE", "put": "PE"}.get(kind.lower())
        if expected_type is None:
            raise ValueError("Derivative kind must be future, call, or put.")
        today = datetime.now(IST).date()
        rows = instruments.loc[
            instruments["exchange"].eq("NFO")
            & instruments["instrument_type"].eq(expected_type)
            & instruments["tradingsymbol"].str.upper().str.startswith(prefix)
            & instruments["expiry"].notna()
            & instruments["expiry"].ge(today)
        ].copy()
        if expiry is not None:
            rows = rows.loc[rows["expiry"].eq(expiry)]
        return rows.sort_values(["expiry", "strike", "tradingsymbol"], na_position="last").reset_index(drop=True)

    def fetch_history(
        self,
        instrument_token: int,
        period: str = "30d",
        interval: str = "5m",
        now: datetime | None = None,
    ) -> pd.DataFrame:
        if period not in PERIOD_DAYS or interval not in INTERVALS:
            raise ValueError(f"Unsupported Kite period/timeframe: {period}, {interval}.")
        end = now or datetime.now(IST)
        start = end - timedelta(days=PERIOD_DAYS[period])
        candles = self.client.historical_data(
            int(instrument_token), start, end, INTERVALS[interval], oi=False
        )
        frame = pd.DataFrame(candles)
        if frame.empty:
            return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
        frame = frame.rename(columns={"date": "timestamp", "oi": "open_interest"})
        frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True).dt.tz_convert(IST)
        frame = frame.set_index("timestamp").sort_index()
        return frame.rename(columns={c: c.lower() for c in frame.columns})

    def fetch_with_hourly(
        self,
        instrument: dict,
        period: str = "30d",
        interval: str = "5m",
    ) -> tuple[pd.DataFrame, pd.DataFrame]:
        bars = self.fetch_history(int(instrument["instrument_token"]), period, interval)
        if bars.empty:
            return bars, bars.copy()
        if interval == "1D":
            return bars, bars.iloc[0:0].copy()
        if interval == "1h":
            hourly = bars.copy()
        else:
            hourly = bars.resample("1h", origin="start_day", offset="15min", label="right", closed="right").agg(
                {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
            ).dropna(subset=["close"])
        hourly["ema_50"] = hourly["close"].ewm(span=50, adjust=False, min_periods=50).mean()
        return bars, hourly

    def quote(self, exchange: str, trading_symbol: str) -> dict:
        key = f"{exchange}:{trading_symbol}"
        data = self.client.quote([key])
        if key not in data:
            raise ValueError(f"Kite has no current quote for {key}.")
        return data[key]

    def equity_margin(self) -> float:
        margins = self.client.margins("equity")
        return float(margins["net"])
