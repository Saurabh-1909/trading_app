from __future__ import annotations

import pandas as pd


STUDIES = ["EMA 20", "EMA 50", "EMA 100", "EMA 200", "Session VWAP"]


def prepare_chart_data(frame: pd.DataFrame, selected_studies: list[str], timeframe: str = "5m") -> tuple[pd.DataFrame, bool]:
    data = frame.tail(240).reset_index()
    data = data.rename(columns={data.columns[0]: "Time"})
    timestamps = pd.DatetimeIndex(data["Time"])
    if timestamps.tz is not None:
        timestamps = timestamps.tz_convert("Asia/Kolkata")
    time_format = "%d %b %Y" if timeframe == "1D" else "%d %b %H:%M"
    data["Time"] = timestamps.strftime(time_format)
    data["Open"] = data["open"]
    data["High"] = data["high"]
    data["Low"] = data["low"]
    data["Close"] = data["close"]
    data["Volume up"] = data["volume"].where(data["close"] >= data["open"], 0)
    data["Volume down"] = data["volume"].where(data["close"] < data["open"], 0)
    data["RSI 14"] = data["rsi"]
    columns = ["Time", "Open", "Close", "Low", "High", "Volume up", "Volume down", "RSI 14"]
    for study in selected_studies:
        column = {"EMA 20": "ema_20", "EMA 50": "ema_50", "EMA 100": "ema_100", "EMA 200": "ema_200", "Session VWAP": "vwap"}[study]
        if column in data:
            data[study] = data[column]
            columns.append(study)
    has_volume = bool(data["volume"].fillna(0).gt(0).any())
    return data[columns], has_volume


def build_chart_option(data: pd.DataFrame, overlays: list[str], has_volume: bool, price_lines: list[dict] | None = None) -> dict:
    series = [
        {
            "type": "candlestick",
            "name": "OHLC",
            "encode": {"x": "Time", "y": ["Open", "Close", "Low", "High"]},
            "xAxisIndex": 0,
            "yAxisIndex": 0,
            "itemStyle": {"color": "#26a69a", "color0": "#ef5350", "borderColor": "#26a69a", "borderColor0": "#ef5350"},
            "markLine": {
                "symbol": ["none", "none"],
                "data": price_lines or [],
            },
        }
    ]
    for study in overlays:
        if study in data:
            series.append({
                "type": "line", "name": study,
                "encode": {"x": "Time", "y": study},
                "xAxisIndex": 0, "yAxisIndex": 0,
                "showSymbol": False, "connectNulls": False,
                "lineStyle": {"width": 1},
            })

    if has_volume:
        series.extend([
            {"type": "bar", "name": "Up volume", "encode": {"x": "Time", "y": "Volume up"}, "xAxisIndex": 1, "yAxisIndex": 1, "barMaxWidth": 8, "itemStyle": {"color": "#26a69a"}},
            {"type": "bar", "name": "Down volume", "encode": {"x": "Time", "y": "Volume down"}, "xAxisIndex": 1, "yAxisIndex": 1, "barMaxWidth": 8, "itemStyle": {"color": "#ef5350"}},
        ])

    rsi_series = {
        "type": "line", "name": "RSI 14", "encode": {"x": "Time", "y": "RSI 14"},
        "xAxisIndex": 2, "yAxisIndex": 2, "showSymbol": False,
        "lineStyle": {"width": 1.5},
        "markLine": {
            "symbol": ["none", "none"],
            "label": {"show": True, "position": "insideEndTop"},
            "data": [{"yAxis": 70, "name": "70"}, {"yAxis": 30, "name": "30"}],
        },
    }
    series.append(rsi_series)
    return {
        "dataset": {"source": data},
        "animation": False,
        "legend": {"type": "scroll", "top": 0},
        "tooltip": {"trigger": "axis", "valueFormatter": "%.2f"},
        "axisPointer": {"link": [{"xAxisIndex": "all"}], "label": {"show": True}},
        "grid": [
            {"left": 58, "right": 18, "top": 38, "height": 340},
            {"left": 58, "right": 18, "top": 405, "height": 78},
            {"left": 58, "right": 18, "top": 508, "height": 86},
        ],
        "xAxis": [
            {"type": "category", "gridIndex": 0, "axisLabel": {"show": False}, "axisTick": {"show": False}, "boundaryGap": False},
            {"type": "category", "gridIndex": 1, "axisLabel": {"show": False}, "axisTick": {"show": False}, "boundaryGap": False},
            {"type": "category", "gridIndex": 2, "axisLabel": {"hideOverlap": True}, "boundaryGap": False},
        ],
        "yAxis": [
            {"type": "value", "gridIndex": 0, "scale": True, "splitNumber": 6, "axisLabel": {"formatter": "₹{value}"}},
            {"type": "value", "gridIndex": 1, "scale": True, "show": has_volume, "splitNumber": 2},
            {"type": "value", "gridIndex": 2, "min": 0, "max": 100, "splitNumber": 4, "axisLabel": {"formatter": "{value}"}},
        ],
        "dataZoom": [
            {"type": "inside", "xAxisIndex": [0, 1, 2], "filterMode": "none"},
            {"type": "slider", "xAxisIndex": [0, 1, 2], "bottom": 0, "height": 14, "filterMode": "none"},
        ],
        "series": series,
    }
