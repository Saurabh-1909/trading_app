from typing import Literal

from pydantic import BaseModel, Field


class MomentumVerdict(BaseModel):
    momentum_regime: Literal["STRONG_BULLISH", "WEAK_BULLISH", "CHOPPY_NEUTRAL", "WEAK_BEARISH", "STRONG_BEARISH"]
    setup_classification: Literal["CONFIRMED_BREAKOUT", "BULL_TRAP", "BEAR_TRAP", "EXHAUSTION_SKIP"]
    momentum_score: int = Field(ge=0, le=100)
    action: Literal["ENTER_LONG", "ENTER_SHORT", "SKIP"]
    reasoning: str
