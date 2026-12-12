from dataclasses import dataclass
import math


@dataclass
class TradePlan:
    side: str
    entry: float
    stop_loss: float
    target: float
    quantity: int
    risk_amount: float


def create_trade_plan(side: str, entry: float, candle_low: float, candle_high: float, atr: float,
                      equity: float, risk_pct: float = 0.01, rr_ratio: float = 2.0) -> TradePlan | None:
    if (side not in ("LONG", "SHORT") or not all(math.isfinite(v) for v in (entry, candle_low, candle_high, atr, equity))
            or entry <= 0 or atr <= 0 or equity <= 0):
        return None
    stop = candle_low - 0.2 * atr if side == "LONG" else candle_high + 0.2 * atr
    per_share = entry - stop if side == "LONG" else stop - entry
    if per_share <= 0:
        return None
    risk_amount = equity * risk_pct
    quantity = int(risk_amount // per_share)
    if quantity < 1:
        return None
    target = entry + rr_ratio * per_share if side == "LONG" else entry - rr_ratio * per_share
    return TradePlan(side, entry, stop, target, quantity, risk_amount)
