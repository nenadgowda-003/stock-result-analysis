"""
ResultScore: -100..+100 from weighted fundamental + surprise components.

Each component scores -1..+1 (linear in its metric, clamped), is weighted per
config.WEIGHTS, and records its inputs so the dashboard can show *why*.
Missing components renormalise the remaining weights rather than scoring zero.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import config


@dataclass
class ResultScore:
    score: float                     # -100..+100
    components: dict[str, dict] = field(default_factory=dict)
    modifiers: list[str] = field(default_factory=list)

    def detail(self) -> dict[str, Any]:
        return {"score": self.score, "components": self.components,
                "modifiers": self.modifiers}


def _clamp(x: float, lo: float = -1.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def _growth(cur: float | None, prev: float | None) -> float | None:
    """% growth, sign-safe for negative bases (loss->profit reads positive)."""
    if cur is None or prev is None or prev == 0:
        return None
    return (cur - prev) / abs(prev) * 100.0


def _pair_score(yoy: float | None, qoq: float | None,
                full_yoy: float, full_qoq: float) -> tuple[float, dict] | None:
    parts, inputs = [], {}
    if yoy is not None:
        parts.append(_clamp(yoy / full_yoy))
        inputs["yoy_pct"] = round(yoy, 2)
    if qoq is not None:
        parts.append(_clamp(qoq / full_qoq))
        inputs["qoq_pct"] = round(qoq, 2)
    if not parts:
        return None
    return sum(parts) / len(parts), inputs


def _surprise(actual: float | None, forecast: float | None) -> float | None:
    if actual is None or forecast is None or forecast == 0:
        return None
    return (actual - forecast) / abs(forecast) * 100.0


def _margin(q: dict) -> float | None:
    rev, ebitda = q.get("revenue"), q.get("ebitda_derived")
    if not rev or ebitda is None:
        return None
    return ebitda / rev * 100.0


def score_result(current: dict, prev1: dict | None, prev2: dict | None,
                 yoy_quarter: dict | None, consensus: dict | None) -> ResultScore:
    """Score `current` against prior quarters and consensus.

    current/prev1/prev2/yoy_quarter: `quarters` rows (dicts); prev1 is the
    immediately preceding quarter, yoy_quarter the same quarter last year
    (may be None). consensus: `consensus` row or None.
    """
    g = config.FULL_SCORE_GROWTH_PCT
    comps: dict[str, tuple[float, dict]] = {}

    # -- revenue growth
    r = _pair_score(_growth(current.get("revenue"),
                            (yoy_quarter or {}).get("revenue")),
                    _growth(current.get("revenue"), (prev1 or {}).get("revenue")),
                    g["revenue_yoy"], g["revenue_qoq"])
    if r:
        comps["revenue_growth"] = r

    # -- PAT growth
    r = _pair_score(_growth(current.get("pat"), (yoy_quarter or {}).get("pat")),
                    _growth(current.get("pat"), (prev1 or {}).get("pat")),
                    g["pat_yoy"], g["pat_qoq"])
    if r:
        comps["pat_growth"] = r

    # -- EBITDA margin delta vs average of last 2 quarters
    cur_m = _margin(current)
    prior = [m for m in (_margin(prev1 or {}), _margin(prev2 or {})) if m is not None]
    if cur_m is not None and prior:
        delta_bps = (cur_m - sum(prior) / len(prior)) * 100.0
        comps["margin_delta"] = (_clamp(delta_bps / config.FULL_SCORE_MARGIN_BPS),
                                 {"margin_pct": round(cur_m, 2),
                                  "delta_bps": round(delta_bps, 0)})

    # -- surprises vs consensus
    if consensus:
        s = _surprise(current.get("eps_diluted") or current.get("eps_basic"),
                      consensus.get("eps_forecast"))
        if s is not None:
            comps["eps_surprise"] = (_clamp(s / config.FULL_SCORE_SURPRISE_PCT),
                                     {"surprise_pct": round(s, 2)})
        s = _surprise(current.get("revenue"), consensus.get("rev_forecast"))
        if s is not None:
            comps["revenue_surprise"] = (_clamp(s / config.FULL_SCORE_SURPRISE_PCT),
                                         {"surprise_pct": round(s, 2)})

    if not comps:
        return ResultScore(0.0, {}, ["no components available"])

    # -- weighted sum with renormalised weights
    total_w = sum(config.WEIGHTS[k] for k in comps)
    raw = sum(config.WEIGHTS[k] * v[0] for k, v in comps.items()) / total_w * 100.0

    modifiers: list[str] = []

    # exceptional items material vs PBT -> damp
    exc, pbt = current.get("exceptional"), current.get("pbt")
    if exc and pbt and abs(exc) > 0.10 * abs(pbt):
        raw *= config.EXCEPTIONAL_ITEMS_DAMP
        modifiers.append(f"exceptional items {exc / abs(pbt) * 100:.0f}% of PBT — damped")

    # standalone-only filing -> damp
    if (current.get("consolidated") or "").startswith("Standalone"):
        raw *= config.STANDALONE_ONLY_DAMP
        modifiers.append("standalone-only filing — damped")

    # 2-quarter trend acceleration in the score's direction -> amplify
    if prev1 and prev2:
        g1 = _growth(current.get("pat"), prev1.get("pat"))
        g0 = _growth(prev1.get("pat"), prev2.get("pat"))
        if g1 is not None and g0 is not None:
            if raw > 0 and g1 > g0 > 0:
                raw *= config.TREND_AMPLIFY
                modifiers.append("PAT growth accelerating — amplified")
            elif raw < 0 and g1 < g0 < 0:
                raw *= config.TREND_AMPLIFY
                modifiers.append("PAT decline accelerating — amplified")

    detail = {k: {"score": round(v[0], 3), "weight": config.WEIGHTS[k], **v[1]}
              for k, v in comps.items()}
    return ResultScore(round(_clamp(raw, -100.0, 100.0), 1), detail, modifiers)
