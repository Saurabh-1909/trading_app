import json

import pandas as pd
import pytest
from botocore.exceptions import ClientError

from src.bedrock_analyst import BedrockMomentumAnalyst
from src.indicators import add_indicators
from src.models import MomentumVerdict
from src.risk_manager import create_trade_plan
from src.strategy import in_active_window


VERDICT = {
    "momentum_regime": "STRONG_BULLISH",
    "setup_classification": "CONFIRMED_BREAKOUT",
    "momentum_score": 88,
    "action": "ENTER_LONG",
    "reasoning": "Price reclaimed VWAP with strong relative volume.",
}


class FakeBedrock:
    def __init__(self):
        self.calls = 0

    def converse(self, **kwargs):
        self.calls += 1
        assert kwargs["toolConfig"]["toolChoice"]["tool"]["name"] == "submit_momentum_verdict"
        return {"output": {"message": {"content": [{"toolUse": {"input": VERDICT}}]}}}


class ThrottledBedrock:
    def __init__(self):
        self.calls = 0

    def converse(self, **kwargs):
        self.calls += 1
        raise ClientError({"Error": {"Code": "ThrottlingException", "Message": "quota exceeded"}}, "Converse")


def test_pydantic_verdict_parsing():
    verdict = MomentumVerdict.model_validate(VERDICT)
    assert verdict.action == "ENTER_LONG"
    with pytest.raises(ValueError):
        MomentumVerdict.model_validate({**VERDICT, "momentum_score": 101})


def test_bedrock_result_is_cached(tmp_path):
    client = FakeBedrock()
    analyst = BedrockMomentumAnalyst({"cache_dir": str(tmp_path), "model_id": "test-model"}, client=client)
    idx = pd.date_range("2026-12-12 09:30", periods=2, freq="5min", tz="Asia/Kolkata")
    frame = pd.DataFrame({"open": [10, 11], "high": [12, 13], "low": [9, 10], "close": [11, 12], "volume": [100, 120]}, index=idx)
    first = analyst.analyze("NHPC.NS", frame)
    second = analyst.analyze("NHPC.NS", frame)
    assert first == second
    assert client.calls == 1
    assert len(list(tmp_path.glob("*.json"))) == 1


def test_bedrock_throttle_fails_safe_without_repeating_calls(tmp_path):
    client = ThrottledBedrock()
    analyst = BedrockMomentumAnalyst({"cache_dir": str(tmp_path), "model_id": "primary", "fallback_model_id": "fallback"}, client)
    frame = pd.DataFrame({"close": [10]}, index=pd.date_range("2026-12-12 09:30", periods=1, freq="5min", tz="Asia/Kolkata"))
    assert analyst.analyze("NHPC.NS", frame).action == "SKIP"
    assert analyst.analyze("NHPC.NS", frame.assign(close=[11])).action == "SKIP"
    # Primary and fallback are tried once; later candidates short-circuit for this run.
    assert client.calls == 2


def test_risk_manager_skips_unwarmed_atr():
    assert create_trade_plan("LONG", 10, 9, 11, float("nan"), 100_000) is None


def test_ist_session_filter_uses_ist_clock():
    # 04:00 UTC is 09:30 IST, the inclusive start of this configured window.
    stamp = pd.Timestamp("2026-12-12 04:00", tz="UTC")
    assert in_active_window(stamp, [["09:30", "11:30"]])
    assert not in_active_window(pd.Timestamp("2026-12-12 03:59", tz="UTC"), [["09:30", "11:30"]])


def test_vwap_resets_on_ist_calendar_date():
    idx = pd.DatetimeIndex(["2026-12-11 15:25", "2026-12-11 15:30", "2026-12-12 09:15"], tz="Asia/Kolkata")
    frame = pd.DataFrame({"open": [10, 10, 20], "high": [10, 10, 20], "low": [10, 10, 20],
                          "close": [10, 10, 20], "volume": [10, 30, 5]}, index=idx)
    result = add_indicators(frame, {"ema_periods": [], "rsi_period": 2, "atr_period": 2, "vol_ma_period": 2})
    assert result.vwap.iloc[0] == pytest.approx(10)
    assert result.vwap.iloc[1] == pytest.approx(10)
    assert result.vwap.iloc[2] == pytest.approx(20)
