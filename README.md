# India Trading Desk

Read-only Streamlit workspace for chart review and rule-based setup planning across NSE/BSE shares, index cash charts, and NSE index derivatives. It supports selectable confluence, opening-range breakout, VWAP reclaim, and trend-continuation playbooks. Plans use a user-entered equity amount, a 1% per-plan risk cap, whole-lot sizing, and manual order placement by the user in Kite.

The app does not submit orders. Its points are rule-based confluence, not a probability or evidence of a profitable strategy. Stops, targets, and size guides omit fees, taxes, slippage, gaps, liquidity, and option payoff complexities. Review the chosen contract and plan before acting.

## Install

```powershell
py -3.11 -m venv .venv311
.\.venv311\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

## Zerodha Kite data

The Kite path needs a Kite Connect app and a valid access token. Tokens expire daily. Copy `.streamlit/secrets.example.toml` to `.streamlit/secrets.toml` and set your API key and the current access token there. That file is ignored by Git. Never commit your API secret or access token. The access token must be refreshed through Zerodha's login flow each day; this app does not store the API secret or automate login.

If Kite rejects the session, create a new access token for the same API key and trading day, replace `access_token`, then fully restart Streamlit. A second login/session generated for that API key can invalidate a previously issued token. The app now distinguishes a rejected token, a missing API permission, and a network connection failure.

To generate and verify a token locally, run `python tools/generate_kite_token.py`. Sign in at the printed Kite URL, enter the fresh `request_token` from the redirect and the API secret for the same API key when prompted. The secret input is hidden and is not saved. Copy the verified access token into `.streamlit/secrets.toml`, then restart Streamlit.

Kite's live and historical market data may require a paid Kite Connect subscription. If credentials are missing or expired, the app reports the issue. Yahoo Finance is available as an explicitly labeled research-only source; do not treat it as live.

## Run

```powershell
streamlit run app.py
```

Choose Kite, instrument type, symbol, timeframe, and playbook. For index derivatives, choose Futures, Call, or Put, then select the exact current contract from Kite's instrument master. The equity amount used for sizing defaults to ₹100,000 and is editable in the sidebar; sizing is rounded down to full lots with a 1% risk cap. Index cash is chart-only.

The app uses completed regular-session candles and omits the overnight closure from intraday charts. The Kite adapter is in `src/kite_provider.py`. The separate CLI/backtester is a research utility and should not be used to infer a live strategy edge without realistic costs and out-of-sample evaluation.
