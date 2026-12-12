from __future__ import annotations

import pandas as pd


def add_indicators(frame: pd.DataFrame, config: dict | None = None) -> pd.DataFrame:
    cfg = config or {}
    out = frame.copy()
    if out.empty:
        return out
    out.columns = [str(c).lower().replace(" ", "_") for c in out.columns]
    for name, default in (("open", 0), ("high", 0), ("low", 0), ("close", 0), ("volume", 0)):
        if name not in out:
            raise ValueError(f"Missing required OHLCV column: {name}")
    ema_periods = cfg.get("ema_periods", [20, 50, 100, 200])
    for period in ema_periods:
        out[f"ema_{period}"] = out.close.ewm(span=period, adjust=False, min_periods=period).mean()

    # Cumulative typical-price volume resets on each IST calendar day.
    idx = pd.DatetimeIndex(out.index)
    if idx.tz is None:
        session_date = idx.date
    else:
        session_date = idx.tz_convert("Asia/Kolkata").date
    typical = (out.high + out.low + out.close) / 3
    pv = typical * out.volume
    out["vwap"] = pv.groupby(session_date).cumsum() / out.volume.groupby(session_date).cumsum().replace(0, float("nan"))

    rsi_n = int(cfg.get("rsi_period", 14))
    delta = out.close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / rsi_n, min_periods=rsi_n, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / rsi_n, min_periods=rsi_n, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, float("nan"))
    out["rsi"] = 100 - (100 / (1 + rs))
    out.loc[(avg_loss == 0) & (avg_gain > 0), "rsi"] = 100

    atr_n = int(cfg.get("atr_period", 14))
    prev_close = out.close.shift(1)
    tr = pd.concat([out.high - out.low, (out.high - prev_close).abs(), (out.low - prev_close).abs()], axis=1).max(axis=1)
    out["atr"] = tr.ewm(alpha=1 / atr_n, min_periods=atr_n, adjust=False).mean()
    vol_n = int(cfg.get("vol_ma_period", 20))
    out["vol_sma"] = out.volume.rolling(vol_n, min_periods=vol_n).mean()
    out["rel_volume"] = out.volume / out.vol_sma.replace(0, float("nan"))
    span = (out.high - out.low).replace(0, float("nan"))
    out["body_pct"] = (out.close - out.open).abs() / span
    out["upper_wick_ratio"] = (out.high - out[["open", "close"]].max(axis=1)) / span
    out["lower_wick_ratio"] = (out[["open", "close"]].min(axis=1) - out.low) / span
    return out
