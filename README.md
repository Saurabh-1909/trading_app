# India share setup finder and intraday engine

Python 3.11+ Streamlit charting workspace and intraday backtester for Indian markets. The website accepts a share, company name, or index; supports 5-minute, 15-minute, hourly, and daily candles; and displays EMA overlays, session VWAP, volume, RSI, ATR, custom support/resistance levels, and the existing rule-based direction, entry, target, and stop analysis. Intraday charts filter to NSE regular-session bars and compress the overnight closure. The chart is inspired by common TradingView workflows and is not TradingView's licensed charting library. The separate CLI backtester also supports optional Amazon Bedrock verification.

## Setup

```bash
py -3.11 -m venv .venv311
# PowerShell: .\.venv311\Scripts\Activate.ps1
# Activate the environment, then:
python -m pip install -r requirements.txt
```

For AI analysis, configure AWS credentials and Bedrock model access through the normal boto3 credential chain. Edit `config.yaml` for trading windows, risk, indicators, and model settings. AI verdicts are cached under `.bedrock_cache/`.

## Commands

```bash
streamlit run app.py
python -m src.main backtest --symbol NHPC.NS --days 30 --quant-only
python -m src.main backtest --symbol NHPC.NS --days 30 --use-ai
python -m src.main live --symbol NHPC.NS
python -m pytest -q
```

Yahoo Finance supplies 5-minute data. `BrokerDataProvider` defines the adapter interface for a broker such as Zerodha Kite or Dhan. The live command polls the feed and evaluates the latest completed candle; Yahoo data may be delayed and is not an order execution connection.

The website's setup zones are technical estimates based on recent candles and a 1:2 risk/reward calculation. They are not live quotes, guaranteed forecasts, or investment advice. Yahoo market data can be delayed or unavailable for some listings.
