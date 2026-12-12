from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pandas as pd
import streamlit as st
import yfinance as yf

from src.data_loader import IST, YahooDataProvider, resolve_indian_symbol
from src.indicators import add_indicators
from src.signal_engine import Setup, analyze_setup


st.set_page_config(page_title="India share setup finder", page_icon=":material/query_stats:", layout="wide")
yf.set_tz_cache_location(str(Path(".yfinance_cache").resolve()))


@st.cache_data(ttl="5m", show_spinner=False)
def load_analysis(query: str, exchange: str) -> tuple[str, pd.DataFrame, pd.DataFrame]:
    symbol = resolve_indian_symbol(query, exchange)
    provider = YahooDataProvider()
    candles, hourly = provider.fetch_with_hourly(symbol, period="30d")
    if candles.empty:
        raise ValueError(f"No recent candles found for {symbol}. Check the share name or ticker.")
    candles = add_indicators(candles)
    # Yahoo's newest 5-minute row may still be forming. Use completed bars only.
    now = pd.Timestamp.now(tz=IST)
    completed = candles.index <= now - timedelta(minutes=5)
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


st.title("India share setup finder", icon=":material/query_stats:")
st.markdown("Enter an Indian share ticker or company name to see the latest 5-minute technical direction and estimated price zones.")

with st.form("share_lookup", border=True):
    col_symbol, col_exchange, col_submit = st.columns([3, 1, 1], vertical_alignment="bottom")
    with col_symbol:
        query = st.text_input("Share name or ticker", value="NHPC", placeholder="Example: NHPC, RELIANCE, or Tata Motors")
    with col_exchange:
        exchange = st.selectbox("Exchange", ["NSE", "BSE"])
    with col_submit:
        submitted = st.form_submit_button("Find setup", type="primary", icon=":material/search:", width="stretch")

st.caption("Uses delayed Yahoo Finance candles. NSE is the default listing; choose BSE when needed.")

if submitted:
    if not query.strip():
        st.error("Enter a share name or ticker symbol.")
    else:
        try:
            with st.spinner("Loading recent candles and calculating indicators…"):
                symbol, candles, hourly = load_analysis(query.strip(), exchange)
                setup = analyze_setup(candles, hourly)
        except Exception as exc:
            st.error(str(exc), title="Could not analyze this share")
        else:
            st.caption(f"Resolved listing: **{symbol}** · latest completed candle: {setup.candle_time.strftime('%d %b %Y, %H:%M IST')}")
            show_setup(setup)

            chart = candles.tail(90).reset_index()
            chart = chart.rename(columns={chart.columns[0]: "Time"})
            chart["Time"] = pd.to_datetime(chart["Time"], utc=True)
            chart_data = chart[["Time", "close", "ema_20", "ema_50", "vwap"]].rename(
                columns={"close": "Close", "ema_20": "EMA 20", "ema_50": "EMA 50", "vwap": "Session VWAP"}
            )
            series = [
                {"type": "line", "name": name, "encode": {"x": "Time", "y": name}, "showSymbol": False,
                 "lineStyle": {"width": 2 if name == "Close" else 1}}
                for name in ("Close", "EMA 20", "EMA 50", "Session VWAP")
            ]
            st.subheader("Recent price action")
            st.echarts_chart(
                {
                    "dataset": {"source": chart_data},
                    "legend": {"type": "scroll"},
                    "tooltip": {"trigger": "axis", "valueFormatter": "₹%.2f"},
                    "xAxis": {"type": "time"},
                    "yAxis": {"type": "value", "scale": True},
                    "dataZoom": [{"type": "inside"}, {"type": "slider"}],
                    "series": series,
                },
                height=420,
                alt=f"Recent {symbol} price with EMA 20, EMA 50, and session VWAP",
            )
            st.caption("Entry and target zones are rule-based estimates from ATR and a 1:2 risk/reward plan. They are not live quotes or guaranteed outcomes.")
else:
    st.info("Enter a ticker or company name above, select NSE or BSE, and choose **Find setup**.", icon=":material/insights:")
