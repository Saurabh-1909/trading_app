from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pandas as pd
import streamlit as st
import yfinance as yf

from src.data_loader import IST, YahooDataProvider, resolve_indian_symbol
from src.indicators import add_indicators
from src.chart_view import STUDIES, build_chart_option, prepare_chart_data
from src.signal_engine import Setup, analyze_setup


st.set_page_config(page_title="India share setup finder", page_icon=":material/query_stats:", layout="wide")
yf.set_tz_cache_location(str(Path(".yfinance_cache").resolve()))
TIMEFRAMES = {"5m": ("30d", "5m"), "15m": ("60d", "15m"), "1h": ("2y", "1h"), "1D": ("5y", "1d")}


@st.cache_data(ttl="5m", show_spinner=False)
def load_analysis(query: str, exchange: str, timeframe: str) -> tuple[str, pd.DataFrame, pd.DataFrame]:
    symbol = resolve_indian_symbol(query, exchange)
    provider = YahooDataProvider()
    period, interval = TIMEFRAMES[timeframe]
    candles, hourly = provider.fetch_with_hourly(symbol, period=period, interval=interval)
    if candles.empty:
        raise ValueError(f"No recent candles found for {symbol}. Check the share name or ticker.")
    candles = add_indicators(candles)
    if timeframe == "1D":
        # A daily OHLCV bar cannot provide an intraday, session-anchored VWAP.
        candles["vwap"] = float("nan")
    # Yahoo's newest intraday row may still be forming. Use completed bars only.
    now = pd.Timestamp.now(tz=IST)
    if timeframe == "1D":
        completed = candles.index.tz_convert(IST).date < now.date()
    else:
        local_index = candles.index.tz_convert(IST)
        # Keep regular NSE cash-session bars only. The chart uses a category axis,
        # so the overnight closure is compressed instead of shown as empty time.
        market_open = (local_index.hour > 9) | ((local_index.hour == 9) & (local_index.minute >= 15))
        market_close = (local_index.hour < 15) | ((local_index.hour == 15) & (local_index.minute < 30))
        bar_minutes = {"5m": 5, "15m": 15, "1h": 60}[timeframe]
        completed = (candles.index <= now - timedelta(minutes=bar_minutes)) & market_open & market_close
    candles = candles.loc[completed]
    if candles.empty:
        raise ValueError("No completed 5-minute candle is available yet. Try again shortly.")
    return symbol, candles, hourly


def price_range(low: float, high: float) -> str:
    return f"₹{low:,.2f} – ₹{high:,.2f}"


def show_setup(setup: Setup) -> None:
    if setup.direction == "BULLISH":
        direction_label = "Bullish · long bias"
        entry_label, target_label = "Buy / entry range", "Sell / target range"
    elif setup.direction == "BEARISH":
        direction_label = "Bearish · short bias"
        entry_label, target_label = "Sell / entry range", "Buy back / target range"
    else:
        direction_label = "Neutral · wait for confirmation"
        entry_label, target_label = "Entry range", "Target range"

    st.subheader("Latest setup")
    with st.container(horizontal=True):
        st.metric("Direction", direction_label, border=True)
        st.metric("Last price", f"₹{setup.latest_price:,.2f}", border=True)
        st.metric("Technical score", f"{setup.confidence_score}/100", border=True)

    if setup.direction == "NEUTRAL":
        st.info("No clear entry range right now. Wait for price and momentum to align.", icon=":material/pause_circle:")
        with st.container(horizontal=True):
            st.metric("Watch buy zone · support", price_range(setup.entry_low, setup.entry_high), border=True)
            st.metric("Watch sell zone · resistance", price_range(setup.target_low, setup.target_high), border=True)
        st.caption("These are conditional watch zones from recent support and resistance, not trade instructions. Wait for direction confirmation.")
        return

    with st.container(horizontal=True):
        st.metric(entry_label, price_range(setup.entry_low, setup.entry_high), border=True)
        st.metric(target_label, price_range(setup.target_low, setup.target_high), border=True)
        st.metric("Stop level", f"₹{setup.stop_loss:,.2f}", border=True)

    st.markdown("**Why this direction**")
    for reason in setup.reasons:
        st.markdown(f"- {reason}")


st.title("India market analysis", icon=":material/query_stats:")
st.markdown("A personal charting workspace for NSE and BSE shares, with technical levels and multi-timeframe candles.")

with st.form("share_lookup", border=True):
    col_symbol, col_exchange, col_interval, col_submit = st.columns([3, 1, 1, 1], vertical_alignment="bottom")
    with col_symbol:
        query = st.text_input("Share, index, or ticker", value="NIFTY", placeholder="Example: NIFTY, RELIANCE, or Tata Motors")
    with col_exchange:
        exchange = st.selectbox("Exchange", ["NSE", "BSE"])
    with col_interval:
        timeframe = st.selectbox("Timeframe", list(TIMEFRAMES), index=0)
    with col_submit:
        submitted = st.form_submit_button("Load chart", type="primary", icon=":material/search:", width="stretch")
    overlay_options = [study for study in STUDIES if not (timeframe == "1D" and study == "Session VWAP")]
    default_overlays = [study for study in ["EMA 20", "EMA 50", "EMA 200", "Session VWAP"] if study in overlay_options]
    overlays = st.multiselect("Chart overlays", overlay_options, default=default_overlays)
    level_col1, level_col2 = st.columns(2)
    with level_col1:
        manual_support = st.number_input("Your support level (optional)", min_value=0.0, value=0.0, step=1.0)
    with level_col2:
        manual_resistance = st.number_input("Your resistance level (optional)", min_value=0.0, value=0.0, step=1.0)

st.caption("Data source: Yahoo Finance · NSE/BSE data can be delayed. NIFTY index symbols are supported.")

if submitted:
    if not query.strip():
        st.error("Enter a share name or ticker symbol.")
    else:
        try:
            with st.spinner("Loading recent candles and calculating indicators…"):
                symbol, candles, hourly = load_analysis(query.strip(), exchange, timeframe)
                setup = analyze_setup(candles, hourly)
        except Exception as exc:
            st.error(str(exc), title="Could not analyze this share")
        else:
            st.caption(f"Resolved listing: **{symbol}** · latest completed candle: {setup.candle_time.strftime('%d %b %Y, %H:%M IST')}")
            show_setup(setup)

            st.subheader(f"{symbol} · {timeframe}")
            chart_data, has_volume = prepare_chart_data(candles, overlays, timeframe)
            price_lines = []
            if setup.direction == "NEUTRAL":
                price_lines.extend([
                    {"name": "Watch buy zone", "yAxis": setup.entry_low, "lineStyle": {"color": "#26a69a", "type": "dashed"}},
                    {"name": "Watch sell zone", "yAxis": setup.target_high, "lineStyle": {"color": "#ef5350", "type": "dashed"}},
                ])
            else:
                price_lines.extend([
                    {"name": "Entry zone low", "yAxis": setup.entry_low, "lineStyle": {"color": "#26a69a", "type": "dashed"}},
                    {"name": "Entry zone high", "yAxis": setup.entry_high, "lineStyle": {"color": "#26a69a", "type": "dashed"}},
                    {"name": "Target", "yAxis": (setup.target_low + setup.target_high) / 2, "lineStyle": {"color": "#5470c6", "type": "dashed"}},
                    {"name": "Stop", "yAxis": setup.stop_loss, "lineStyle": {"color": "#ef5350", "type": "dashed"}},
                ])
            if manual_support > 0:
                price_lines.append({"name": "My support", "yAxis": manual_support, "lineStyle": {"color": "#fac858", "type": "dotted"}})
            if manual_resistance > 0:
                price_lines.append({"name": "My resistance", "yAxis": manual_resistance, "lineStyle": {"color": "#fac858", "type": "dotted"}})
            st.echarts_chart(
                build_chart_option(chart_data, overlays, has_volume, price_lines),
                height=640,
                alt=f"{symbol} {timeframe} candles with selected moving averages, volume, and RSI 14",
            )
            if not has_volume:
                st.caption("Volume is not supplied for this index, so the volume pane is empty and the setup score excludes volume confirmation.")

            last = candles.iloc[-1]
            snapshot = {
                "RSI 14": float(last.rsi) if pd.notna(last.rsi) else None,
                "ATR 14": float(last.atr) if pd.notna(last.atr) else None,
                "Relative volume": float(last.rel_volume) if pd.notna(last.rel_volume) else None,
                "EMA 20": float(last.ema_20) if pd.notna(last.ema_20) else None,
                "EMA 50": float(last.ema_50) if pd.notna(last.ema_50) else None,
                "EMA 100": float(last.ema_100) if pd.notna(last.ema_100) else None,
                "EMA 200": float(last.ema_200) if pd.notna(last.ema_200) else None,
                "Session VWAP": float(last.vwap) if pd.notna(last.vwap) else None,
            }
            st.subheader("Indicator readings")
            st.dataframe(pd.DataFrame([snapshot]), hide_index=True, alt=f"Latest indicator readings for {symbol}")
            st.caption("Entry and target zones are rule-based estimates from ATR and a 1:2 risk/reward plan. They are not live quotes or guaranteed outcomes.")
            with st.container(border=True):
                st.subheader("My chart notes")
                st.text_area("Notes for this symbol", key=f"notes_{symbol}", placeholder="Record your own levels, setup reasoning, or questions…")
                st.caption("Notes are kept in this browser session and are not shared or saved to a trading account.")
else:
    st.info("Enter a share, index, or company name, choose an exchange and timeframe, then select **Load chart**.", icon=":material/insights:")
