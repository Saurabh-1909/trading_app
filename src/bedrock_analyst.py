from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
from typing import Any

import boto3
from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError

from .models import MomentumVerdict

logger = logging.getLogger(__name__)

VERDICT_SCHEMA = {
    "type": "object",
    "properties": {
        "momentum_regime": {"type": "string", "enum": ["STRONG_BULLISH", "WEAK_BULLISH", "CHOPPY_NEUTRAL", "WEAK_BEARISH", "STRONG_BEARISH"]},
        "setup_classification": {"type": "string", "enum": ["CONFIRMED_BREAKOUT", "BULL_TRAP", "BEAR_TRAP", "EXHAUSTION_SKIP"]},
        "momentum_score": {"type": "integer", "minimum": 0, "maximum": 100},
        "action": {"type": "string", "enum": ["ENTER_LONG", "ENTER_SHORT", "SKIP"]},
        "reasoning": {"type": "string"},
    },
    "required": ["momentum_regime", "setup_classification", "momentum_score", "action", "reasoning"],
    "additionalProperties": False,
}


class BedrockMomentumAnalyst:
    def __init__(self, config: dict[str, Any], client: Any | None = None):
        self.config = config
        self.client = client or boto3.client("bedrock-runtime", region_name=config.get("region_name", "us-east-1"))
        self.cache_dir = Path(config.get("cache_dir", ".bedrock_cache"))
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._service_unavailable = False

    @staticmethod
    def _safe_skip(reason: str) -> MomentumVerdict:
        return MomentumVerdict(momentum_regime="CHOPPY_NEUTRAL", setup_classification="EXHAUSTION_SKIP", momentum_score=0, action="SKIP", reasoning=reason)

    def _cache_path(self, model_id: str, symbol: str, payload: Any) -> Path:
        raw = json.dumps([model_id, symbol, payload], sort_keys=True, default=str, separators=(",", ":"))
        return self.cache_dir / f"{hashlib.sha256(raw.encode()).hexdigest()}.json"

    def analyze(self, symbol: str, candles, hourly_context: Any = None) -> MomentumVerdict:
        rows = candles.tail(int(self.config.get("lookback_candles", 12)))
        cols = [c for c in ("open", "high", "low", "close", "volume", "ema_20", "ema_50", "ema_100", "ema_200", "vwap", "rsi", "rel_volume") if c in rows]
        records = []
        for ts, row in rows[cols].iterrows():
            rec = {"timestamp": ts.isoformat() if hasattr(ts, "isoformat") else str(ts)}
            rec.update({k: (None if v != v else float(v)) for k, v in row.items()})
            records.append(rec)
        context = {"candles": records, "hourly_trend": hourly_context}
        model_id = self.config.get("model_id", "amazon.nova-pro-v1:0")
        cached = self._cache_path(model_id, symbol, context)
        if cached.exists():
            try:
                return MomentumVerdict.model_validate_json(cached.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                logger.warning("Ignoring invalid Bedrock cache entry %s", cached)
        if self._service_unavailable:
            return self._safe_skip("Bedrock unavailable earlier in this run; skipping further API calls")
        prompt = ("Act as an institutional NSE intraday price-action analyst. Assess momentum conviction and bull/bear trap risk. "
                  "Use only the supplied closed 5-minute candles and hourly trend. Return an action only for a clear setup; otherwise SKIP.\n"
                  + json.dumps(context, separators=(",", ":"), default=str))
        tool = {"toolSpec": {"name": "submit_momentum_verdict", "description": "Return the structured momentum assessment", "inputSchema": {"json": VERDICT_SCHEMA}}}
        try:
            response = self._call_with_fallback(model_id, tool, prompt)
            parsed = self._extract_tool_input(response)
            verdict = MomentumVerdict.model_validate(parsed)
            cached.write_text(verdict.model_dump_json(), encoding="utf-8")
            return verdict
        except (NoCredentialsError, BotoCoreError, ClientError, ValueError, KeyError, TypeError) as exc:
            logger.warning("Bedrock momentum analysis failed safely: %s", exc)
            self._service_unavailable = True
            verdict = self._safe_skip(f"AI unavailable or returned an invalid response: {type(exc).__name__}")
            # Cache the safe failure too, so a rerun does not repeat a known failing request.
            try:
                cached.write_text(verdict.model_dump_json(), encoding="utf-8")
            except OSError as cache_error:
                logger.warning("Could not cache safe Bedrock failure: %s", cache_error)
            return verdict

    def _call_with_fallback(self, model_id: str, tool: dict, prompt: str):
        args = {"messages": [{"role": "user", "content": [{"text": prompt}]}],
                "toolConfig": {"tools": [tool], "toolChoice": {"tool": {"name": "submit_momentum_verdict"}}},
                "inferenceConfig": {"maxTokens": int(self.config.get("max_tokens", 400)), "temperature": float(self.config.get("temperature", 0.0))}}
        try:
            return self.client.converse(modelId=model_id, **args)
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            if code not in ("ThrottlingException", "TooManyRequestsException"):
                raise
            fallback = self.config.get("fallback_model_id")
            if not fallback or fallback == model_id:
                raise
            logger.warning("Bedrock throttled %s; retrying with %s", model_id, fallback)
            return self.client.converse(modelId=fallback, **args)

    @staticmethod
    def _extract_tool_input(response: dict) -> dict:
        for block in response.get("output", {}).get("message", {}).get("content", []):
            if "toolUse" in block:
                return block["toolUse"]["input"]
        raise ValueError("Bedrock response did not contain the required verdict tool")
