# India share setup finder and intraday engine

Python 3.11+ Streamlit website and intraday backtester for Indian equities. The website accepts a ticker or company name, resolves NSE or BSE listings, and shows a rule-based direction, entry zone, target zone, stop level, and recent price chart using EMA, session VWAP, RSI, volume, and ATR. The separate CLI backtester also supports optional Amazon Bedrock verification.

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
