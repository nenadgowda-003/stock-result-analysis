"""
Market context for call construction: live quote, ATR, SMC levels,
post-announcement reaction.
"""
from __future__ import annotations

from typing import Any

from core.tvremix_client import TvRemixClient


def atr_from_bars(bars: list[dict], period: int = 14) -> float | None:
    """Wilder-style ATR from daily OHLCV bars (oldest..newest, t/o/h/l/c/v keys)."""
    if len(bars) < period + 1:
        return None
    trs = []
    for prev, cur in zip(bars[-period - 1:-1], bars[-period:]):
        h, l, pc = cur.get("h"), cur.get("l"), prev.get("c")
        if None in (h, l, pc):
            return None
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    return sum(trs) / len(trs) if trs else None


def context(tv: TvRemixClient, tv_symbol: str) -> dict[str, Any]:
    """Quote + ATR + prior close + nearest SMC levels for one symbol."""
    out: dict[str, Any] = {"symbol": tv_symbol}
    try:
        quote = tv.get_quotes_batch([tv_symbol]).get(tv_symbol, {})
    except Exception:
        quote = {}
    out["price"] = quote.get("price") or quote.get("close")
    out["change_pct"] = quote.get("change_percent")
    out["volume"] = quote.get("volume")

    try:
        bars = tv.get_ohlcv(tv_symbol, "1D", bars=40)
    except Exception:
        bars = []
    out["atr"] = atr_from_bars(bars)
    out["prev_close"] = bars[-2].get("c") if len(bars) >= 2 else None
    out["avg_volume_20d"] = (
        sum(b.get("v") or 0 for b in bars[-21:-1]) / 20
        if len(bars) >= 21 else None)

    try:
        smc = tv.analyze_smc(tv_symbol, "1D")
    except Exception:
        smc = {}
    out["smc"] = smc
    return out


def reaction(ctx: dict[str, Any]) -> dict[str, Any]:
    """Post-announcement market verdict from the live context (intraday calls).

    direction: +1 up / -1 down / 0 unclear; volume_confirmed: today's volume
    already exceeds the 20d average.
    """
    chg = ctx.get("change_pct")
    vol, avg = ctx.get("volume"), ctx.get("avg_volume_20d")
    return {
        "direction": 0 if chg is None or abs(chg) < 0.5 else (1 if chg > 0 else -1),
        "change_pct": chg,
        "volume_confirmed": bool(vol and avg and vol > avg),
    }
