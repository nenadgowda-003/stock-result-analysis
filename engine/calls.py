"""
Score + market context -> TradeCall (futures/cash directional).

INTRADAY  (filed 09:15-15:30 IST): reaction-confirmed — the live price/volume
          move must agree with the score's direction, else NO-TRADE.
OVERNIGHT (filed outside market hours): gap plan for the next open with
          continuation and exhaustion branches.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any

import config
from engine.score import ResultScore


@dataclass
class TradeCall:
    symbol: str
    qe_date: str
    call_type: str          # INTRADAY | OVERNIGHT
    direction: str          # LONG | SHORT | NO-TRADE
    conviction: str | None
    score: float
    entry_low: float | None = None
    entry_high: float | None = None
    stop: float | None = None
    target: float | None = None
    lot_size: int = 0
    lots: int = 0
    notes: list[str] = field(default_factory=list)
    score_detail: dict[str, Any] = field(default_factory=dict)

    def row(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol, "qe_date": self.qe_date,
            "call_type": self.call_type, "direction": self.direction,
            "conviction": self.conviction, "score": self.score,
            "score_detail": {**self.score_detail, "notes": self.notes},
            "entry_low": self.entry_low, "entry_high": self.entry_high,
            "stop": self.stop, "target": self.target,
            "lot_size": self.lot_size, "lots": self.lots,
            "generated_at": dt.datetime.now().isoformat(timespec="seconds"),
        }


def _conviction(score: float) -> str | None:
    label = None
    for floor, name in config.CONVICTION_BANDS:
        if abs(score) >= floor:
            label = name
    return label


def _in_market_hours(t: dt.datetime) -> bool:
    hm = t.strftime("%H:%M")
    return config.MARKET_OPEN <= hm <= config.MARKET_CLOSE


def _nearest_smc_level(smc: dict, price: float, side: str) -> float | None:
    """Closest SMC level below (side='below') / above the price, if any."""
    levels: list[float] = []
    for key in ("order_blocks", "fvgs", "levels", "zones"):
        for item in smc.get(key) or []:
            for v in (item.get("low"), item.get("high"), item.get("price"),
                      item.get("level")):
                if isinstance(v, (int, float)):
                    levels.append(float(v))
    below = [l for l in levels if l < price]
    above = [l for l in levels if l > price]
    if side == "below":
        return max(below) if below else None
    return min(above) if above else None


def _size(price: float, stop: float, lot_size: int) -> int:
    risk_per_share = abs(price - stop)
    if risk_per_share <= 0 or lot_size <= 0:
        return 0
    risk_budget = config.CAPITAL * config.RISK_PER_TRADE_PCT / 100.0
    return max(0, int(risk_budget / (risk_per_share * lot_size)))


def build_call(symbol: str, qe_date: str, result: ResultScore,
               ctx: dict[str, Any], reaction: dict[str, Any] | None,
               lot_size: int, filed_at: dt.datetime | None = None) -> TradeCall:
    filed_at = filed_at or dt.datetime.now()
    intraday = _in_market_hours(filed_at)
    call_type = "INTRADAY" if intraday else "OVERNIGHT"
    score = result.score

    call = TradeCall(symbol=symbol, qe_date=qe_date, call_type=call_type,
                     direction="NO-TRADE", conviction=None, score=score,
                     lot_size=lot_size, score_detail=result.detail())

    if abs(score) < config.NEUTRAL_BAND:
        call.notes.append(f"score {score} inside neutral band ±{config.NEUTRAL_BAND}")
        return call

    direction = "LONG" if score > 0 else "SHORT"
    price, atr = ctx.get("price"), ctx.get("atr")
    if not price or not atr:
        call.notes.append("no price/ATR context — cannot construct levels")
        return call

    # intraday: the tape must agree with the fundamentals
    if intraday and reaction:
        want = 1 if score > 0 else -1
        if reaction["direction"] == -want:
            call.notes.append(
                f"market reaction ({reaction.get('change_pct')}%) contradicts "
                f"score {score} — downgraded to NO-TRADE")
            return call
        if reaction["direction"] == want and reaction.get("volume_confirmed"):
            call.notes.append("reaction confirmed with above-average volume")

    sign = 1 if direction == "LONG" else -1
    stop = price - sign * config.ATR_STOP_MULT * atr
    # clamp the stop to the nearest SMC level just beyond it, if closer —
    # but never closer than 0.5×ATR (a too-tight stop degenerates the levels)
    smc_stop = _nearest_smc_level(ctx.get("smc") or {}, price,
                                  "below" if sign > 0 else "above")
    if smc_stop is not None:
        clamped = smc_stop - sign * 0.1 * atr   # a touch beyond the level
        if 0.5 * atr <= abs(price - clamped) < abs(price - stop):
            stop = clamped
            call.notes.append("stop clamped to SMC level")
    target = price + sign * config.TARGET_R_MULT * abs(price - stop)

    if intraday:
        call.entry_low, call.entry_high = sorted((price, price + sign * 0.25 * atr))
        call.notes.append("enter at market / shallow pullback")
    else:
        # overnight gap plan around the current close
        call.entry_low, call.entry_high = sorted((price - 0.3 * atr,
                                                  price + 0.3 * atr))
        call.notes.append(
            f"gap plan: open inside zone → {direction.lower()} on continuation; "
            "open gapping >1×ATR in call direction → wait for first 15m range "
            "before entry (exhaustion risk)")

    call.direction = direction
    call.conviction = _conviction(score)
    call.stop = round(stop, 2)
    call.target = round(target, 2)
    call.entry_low = round(call.entry_low, 2)
    call.entry_high = round(call.entry_high, 2)
    call.lots = _size(price, stop, lot_size)
    if call.lots == 0 and lot_size > 0:
        one_lot_risk = abs(price - stop) * lot_size
        need = one_lot_risk * 100.0 / config.RISK_PER_TRADE_PCT
        call.notes.append(
            f"0 lots: one lot risks ₹{one_lot_risk:,.0f} > budget "
            f"₹{config.CAPITAL * config.RISK_PER_TRADE_PCT / 100:,.0f} "
            f"(needs ≥₹{need:,.0f} capital at {config.RISK_PER_TRADE_PCT}% risk)")
    return call
