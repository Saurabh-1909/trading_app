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
    capital_required: float
    lot_size: int = 1


def create_trade_plan(side: str, entry: float, candle_low: float, candle_high: float, atr: float,
                      equity: float, risk_pct: float = 0.01, rr_ratio: float = 2.0,
                      lot_size: int = 1, stop_override: float | None = None) -> TradePlan | None:
    if (side not in ("LONG", "SHORT") or not all(math.isfinite(v) for v in (entry, candle_low, candle_high, atr, equity))
            or entry <= 0 or atr <= 0 or equity <= 0 or lot_size < 1):
        return None
    stop = stop_override if stop_override is not None else (candle_low - 0.2 * atr if side == "LONG" else candle_high + 0.2 * atr)
    if not math.isfinite(stop):
        return None
    per_share = entry - stop if side == "LONG" else stop - entry
    if per_share <= 0:
        return None
    risk_amount = equity * risk_pct
    units_per_lot = per_share * lot_size
    lots = int(risk_amount // units_per_lot)
    quantity = lots * lot_size
    if quantity < lot_size:
        return None
    target = entry + rr_ratio * per_share if side == "LONG" else entry - rr_ratio * per_share
    return TradePlan(side, entry, stop, target, quantity, per_share * quantity, entry * quantity, lot_size)
