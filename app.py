from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import streamlit as st
import yfinance as yf

from src.chart_view import STUDIES, build_chart_option, prepare_chart_data
from src.data_loader import IST, YahooDataProvider, resolve_indian_symbol
from src.indicators import add_indicators
from src.risk_manager import create_trade_plan
from src.signal_engine import Setup, analyze_setup

st.set_page_config(page_title="India Trading Desk", page_icon=":material/query_stats:", layout="wide")
yf.set_tz_cache_location(str(Path(".yfinance_cache").resolve()))
TIMEFRAMES = {"5m": ("30d", "5m"), "15m": ("60d", "15m"), "1h": ("2y", "1h"), "1D": ("5y", "1d")}
STRATEGIES = ["Confluence", "Opening-range breakout", "VWAP pullback / reclaim", "Trend continuation"]


def secrets_value(name: str) -> str:
    try:
        return str(st.secrets["kite"].get(name, "")).strip()
    except Exception:
        return ""


@st.cache_resource(show_spinner=False)
def kite_provider(api_key: str, access_token: str):
    try:
        from src.kite_provider import KiteMarketDataProvider
    except ModuleNotFoundError as exc:
        if exc.name == "kiteconnect":
            raise RuntimeError("Kite SDK is not installed. Run `python -m pip install -r requirements.txt` and restart the app.") from exc
        raise
    return KiteMarketDataProvider(api_key, access_token)


@st.cache_data(ttl=86400, show_spinner=False)
def load_instruments(_provider, exchange: str) -> pd.DataFrame:
    return _provider.instruments(exchange)


@st.cache_data(ttl=30, show_spinner=False)
def load_kite_bars(_provider, token: int, period: str, interval: str):
    return _provider.fetch_with_hourly({"instrument_token": token}, period, interval)


@st.cache_data(ttl=300, show_spinner=False)
def load_yahoo(query: str, exchange: str, timeframe: str):
    symbol = resolve_indian_symbol(query, exchange)
    period, interval = TIMEFRAMES[timeframe]
    return symbol, YahooDataProvider().fetch_with_hourly(symbol, period=period, interval=interval)


def completed_session_bars(frame: pd.DataFrame, timeframe: str) -> pd.DataFrame:
    if frame.empty:
        return frame
    now = pd.Timestamp.now(tz=IST)
    if timeframe == "1D":
        return frame.loc[frame.index.tz_convert(IST).date < now.date()]
    idx = frame.index.tz_convert(IST)
    in_session = (((idx.hour > 9) | ((idx.hour == 9) & (idx.minute >= 15)))
                  & ((idx.hour < 15) | ((idx.hour == 15) & (idx.minute < 30))))
    minutes = {"5m": 5, "15m": 15, "1h": 60}[timeframe]
    return frame.loc[(frame.index <= now - timedelta(minutes=minutes)) & in_session]


def price_range(low: float | None, high: float | None) -> str:
    if low is None or high is None:
        return "—"
    return f"₹{low:,.2f} – ₹{high:,.2f}"


def render_setup(setup: Setup, strategy: str, source: str, last_quote: dict | None,
                 equity: float, lot_size: int, instrument_kind: str, derivative_kind: str = "future",
                 timeframe: str = "5m") -> None:
    st.subheader("Trade plan")
    live_quote_ok = source != "Zerodha Kite"
    if source.startswith("Yahoo Finance"):
        st.warning("Research mode: Yahoo candles can be delayed. Treat these levels as historical analysis; they are not a live trade plan.", icon=":material/wifi_off:")
    if last_quote:
        quote_time = last_quote.get("timestamp") or last_quote.get("last_trade_time")
        quote_price = last_quote.get("last_price")
        if quote_time is not None:
            qt = pd.Timestamp(quote_time)
            qt = qt.tz_localize(IST) if qt.tzinfo is None else qt.tz_convert(IST)
            age = (pd.Timestamp.now(tz=IST) - qt).total_seconds()
            st.caption(f"Kite quote: ₹{float(quote_price):,.2f} · exchange time {qt.strftime('%H:%M:%S IST')} · {max(0, int(age))}s old")
            market_time = qt.hour * 60 + qt.minute
            now_ist = pd.Timestamp.now(tz=IST)
            now_minutes = now_ist.hour * 60 + now_ist.minute
            live_quote_ok = (age <= 90 and qt.date() == now_ist.date() and qt.weekday() < 5
                             and 555 <= market_time < 930 and now_ist.weekday() < 5
                             and 555 <= now_minutes < 930)
        if not live_quote_ok:
            st.error("Kite quote is missing, stale, or outside regular market hours. Chart review is available, but this page will not show a current trade plan.")
    with st.container(horizontal=True):
        st.metric("Direction", setup.direction if setup.direction != "NEUTRAL" else "WAIT", border=True)
        st.metric("Last completed candle", f"₹{setup.latest_price:,.2f}", border=True)
        st.metric("Confluence points", f"{setup.confluence_score}/100", border=True)
        st.metric("Playbook", strategy, border=True)
    if setup.direction == "NEUTRAL":
        st.info("No qualified setup for this playbook. Wait for a trigger; do not force a trade.")
        for reason in setup.reasons:
            st.markdown(f"- {reason}")
        return
    if source == "Zerodha Kite" and not live_quote_ok:
        st.info("Wait for a fresh in-session quote before using the setup levels.")
        return
    if timeframe == "1D":
        st.info("Daily candles are for context only. Switch to 5m, 15m, or 1h for intraday planning.")
        return

    if instrument_kind == "Index derivative" and derivative_kind in ("call", "put") and setup.direction == "BEARISH":
        st.info("This planner does not size short option trades. The selected option contract is weakening; wait or review a different contract manually.")
        for reason in setup.reasons:
            st.markdown(f"- {reason}")
        return

    with st.container(horizontal=True):
        st.metric("Planned entry zone", price_range(setup.entry_low, setup.entry_high), border=True)
        st.metric("Stop level", f"₹{setup.stop_loss:,.2f}", border=True)
        st.metric("Target (2R)", price_range(setup.target_low, setup.target_high), border=True)
    for reason in setup.reasons:
        st.markdown(f"- {reason}")

    if source == "Yahoo Finance (research only)":
        st.info("This research data source can show the chart and technical levels, but not a live position-size plan. Switch to Kite with a current token for in-session planning.")
        return

    plan = create_trade_plan(
        "LONG" if setup.direction == "BULLISH" else "SHORT", setup.latest_price,
        setup.latest_price, setup.latest_price, 1.0,
        equity=equity, risk_pct=0.01, rr_ratio=2.0, lot_size=lot_size,
        stop_override=float(setup.stop_loss),
    )
    # The setup's actual stop is derived from its signal candle; sizing uses exactly that stop distance.
    if plan and instrument_kind != "Index":
        st.subheader("Position size guide")
        st.write(f"**{plan.quantity:,} {('units' if lot_size == 1 else f'units ({plan.quantity // lot_size} lots × {lot_size})')}** · estimated risk ₹{plan.risk_amount:,.2f} · gross value ₹{plan.capital_required:,.2f}")
        st.caption(f"Sizing uses the ₹{equity:,.0f} equity amount you entered, caps planned risk at 1%, and rounds down to full lots. Costs, slippage, gaps, and option-specific payoff are not included. This prepares a plan only; place or reject it yourself in Kite.")
    elif instrument_kind == "Index":
        st.caption("Index cash is a reference chart only; use an actual derivative contract for quantity and risk planning.")
    else:
        st.warning("Risk budget is smaller than one share/contract lot at this stop distance, so no valid quantity is available.")


st.title("India Trading Desk", icon=":material/query_stats:")
st.markdown("A read-only setup workspace for NSE/BSE shares and index derivatives. It prepares levels and position sizing; **you place every order manually in Kite**.")

with st.sidebar:
    st.header("Account risk")
    equity = st.number_input("Equity for sizing (₹)", min_value=1_000.0, value=100_000.0, step=10_000.0, help="Enter the account equity you want this plan sized against. This is not fetched or inferred from your broker margin.")
    st.metric("Maximum risk per plan", f"₹{equity * 0.01:,.0f}")
    st.caption("Fixed risk limit: 1% of the equity amount entered above.")

data_source = st.radio("Market data", ["Zerodha Kite", "Yahoo Finance (research only)"], horizontal=True)
kind = st.radio("Instrument", ["Share", "Index", "Index derivative"], horizontal=True)

with st.form("setup_form", border=True):
    c1, c2, c3, c4 = st.columns([2.4, 1, 1, 1.5], vertical_alignment="bottom")
    with c1:
        query = st.text_input("Symbol or company", value="NIFTY" if kind != "Share" else "RELIANCE", placeholder="RELIANCE, NIFTY, BANKNIFTY")
    with c2:
        exchange = st.selectbox("Exchange", ["NSE", "BSE"], disabled=(kind != "Share"))
    with c3:
        timeframe = st.selectbox("Timeframe", list(TIMEFRAMES), index=0)
    with c4:
        strategy = st.selectbox("Setup playbook", STRATEGIES)
    derivative_kind = "future"
    selected_contract = ""
    if kind == "Index derivative":
        d1, d2 = st.columns(2)
        with d1:
            derivative_kind = st.selectbox("Contract type", ["future", "call", "put"], format_func=lambda x: {"future": "Futures", "call": "Call option", "put": "Put option"}[x])
        with d2:
            st.caption("Choose the exact expiry and strike after loading the current Kite contract list.")
    overlays = st.multiselect("Chart overlays", STUDIES, default=["EMA 20", "EMA 50", "EMA 200", "Session VWAP"])
    equity_col, index_col = st.columns(2)
    with equity_col:
        support = st.number_input("Your support (optional)", min_value=0.0, value=0.0, step=1.0)
    with index_col:
        resistance = st.number_input("Your resistance (optional)", min_value=0.0, value=0.0, step=1.0)
    submitted = st.form_submit_button("Load market and evaluate", type="primary", icon=":material/search:", width="stretch")

if data_source == "Zerodha Kite":
    st.caption("Live data path: Zerodha Kite Connect. Configure a current daily access token in .streamlit/secrets.toml; tokens expire each day. The app never sends orders.")
else:
    st.caption("Yahoo Finance is for chart review only. It may be delayed and must not be used as a live execution reference.")

if submitted:
    try:
        quote = None
        lot_size = 1
        if data_source == "Zerodha Kite":
            api_key, access_token = secrets_value("api_key"), secrets_value("access_token")
            if not api_key or not access_token:
                raise ValueError("Kite credentials are not configured. Add [kite] api_key and access_token to .streamlit/secrets.toml; refresh the token daily. See README.")
            provider = kite_provider(api_key, access_token)
            with st.spinner("Checking Kite session and loading current instruments…"):
                provider.check_session()
                exchange_for_instruments = "NFO" if kind == "Index derivative" else ("NSE" if kind == "Index" else exchange)
                instruments = load_instruments(provider, exchange_for_instruments)
            if kind == "Share":
                instrument = provider.find_equity(instruments, query, exchange)
            elif kind == "Index":
                instrument = provider.find_index(instruments, query)
            else:
                underlying = {"NIFTY": "NIFTY 50", "NIFTY50": "NIFTY 50", "BANKNIFTY": "NIFTY BANK", "BANK NIFTY": "NIFTY BANK"}.get(query.strip().upper(), query.strip().upper())
                contracts = provider.derivative_contracts(instruments, underlying, derivative_kind)
                if contracts.empty:
                    raise ValueError(f"No active {derivative_kind} contracts found for {underlying}.")
                contracts["label"] = contracts.apply(lambda r: f"{r.tradingsymbol} · expiry {r.expiry} · strike {r.strike:g} · lot {int(r.lot_size)}", axis=1)
                selected_contract = st.selectbox("Select exact contract", contracts["label"].tolist(), key="contract_picker")
                instrument = contracts.loc[contracts.label.eq(selected_contract)].iloc[0].to_dict()
                lot_size = int(instrument["lot_size"])
            period, interval = TIMEFRAMES[timeframe]
            with st.spinner("Loading Kite candles and current quote…"):
                candles, hourly = load_kite_bars(provider, int(instrument["instrument_token"]), period, interval)
                quote = provider.quote(str(instrument["exchange"]), str(instrument["tradingsymbol"]))
            resolved = f"{instrument['exchange']}:{instrument['tradingsymbol']}"
        else:
            if kind == "Index derivative":
                raise ValueError("Yahoo research mode supports shares and index cash charts. Use Kite for exact derivative contracts.")
            resolved, (candles, hourly) = load_yahoo(query, "NSE" if kind == "Index" else exchange, timeframe)
            if kind == "Index":
                resolved = resolve_indian_symbol(query, "NSE")

        candles = completed_session_bars(candles, timeframe)
        if candles.empty:
            raise ValueError("No completed regular-session candle is available. Check the exchange session or try again after a candle closes.")
        candles = add_indicators(candles)
        setup = analyze_setup(candles, hourly, strategy=strategy)
        st.caption(f"Instrument: **{resolved}** · latest closed candle {setup.candle_time.strftime('%d %b %Y, %H:%M IST')} · source: {data_source}")
        render_setup(setup, strategy, data_source, quote, equity, lot_size, kind, derivative_kind, timeframe)

        st.subheader(f"{resolved} · {timeframe}")
        chart_data, has_volume = prepare_chart_data(candles, overlays, timeframe)
        lines = []
        if setup.direction != "NEUTRAL":
            lines += [
                {"name": "Entry low", "yAxis": setup.entry_low, "lineStyle": {"color": "#26a69a", "type": "dashed"}},
                {"name": "Entry high", "yAxis": setup.entry_high, "lineStyle": {"color": "#26a69a", "type": "dashed"}},
                {"name": "Target", "yAxis": (setup.target_low + setup.target_high) / 2, "lineStyle": {"color": "#5470c6", "type": "dashed"}},
                {"name": "Stop", "yAxis": setup.stop_loss, "lineStyle": {"color": "#ef5350", "type": "dashed"}},
            ]
        if support:
            lines.append({"name": "My support", "yAxis": support, "lineStyle": {"color": "#fac858", "type": "dotted"}})
        if resistance:
            lines.append({"name": "My resistance", "yAxis": resistance, "lineStyle": {"color": "#fac858", "type": "dotted"}})
        st.echarts_chart(build_chart_option(chart_data, overlays, has_volume, lines), height=640,
                         alt=f"{resolved} {timeframe} candles with EMA, VWAP, volume, and RSI")
        last = candles.iloc[-1]
        readings = {"RSI 14": last.rsi, "ATR 14": last.atr, "Relative volume": last.rel_volume,
                    "EMA 20": last.ema_20, "EMA 50": last.ema_50, "EMA 100": last.ema_100,
                    "EMA 200": last.ema_200, "Session VWAP": last.vwap}
        st.subheader("Latest indicator readings")
        st.dataframe(pd.DataFrame([{k: None if pd.isna(v) else float(v) for k, v in readings.items()}]), hide_index=True, alt=f"Indicator readings for {resolved}")
        st.caption("Confluence points are rule counts, not a probability or a proven trading edge. Stops, targets, and sizing omit transaction costs, slippage, and gap risk. For options, the chart analyzes the selected option contract itself; its price behavior may differ from the underlying index.")
        with st.expander("My notes"):
            st.text_area("Notes for this setup", key=f"notes_{resolved}", placeholder="Record your own levels and reasoning…")
    except Exception as exc:
        st.error(str(exc), title="Could not prepare this setup")
else:
    st.info("Choose your data source, instrument and playbook, then load the market to see the latest setup plan.")
