"""
Backtest: replay the last 2 result seasons for the F&O universe.

For each symbol × backtest quarter: ingest that quarter's filing + the two
before it from NSE, score with the SAME score.py path (fundamentals-only —
past consensus is not retrievable; stated in the output), then measure
realised T+1/T+5/T+20 returns from daily OHLCV anchored to the first session
after the broadcast datetime.

Run:  python -m engine.backtest [--limit N]
"""
from __future__ import annotations

import argparse
import bisect
import datetime as dt
import json
import sys
import time

import config
from core.fno_universe import fno_lots, to_tv
from core.nse_client import NseClient
from core.store import Store
from core.tvremix_client import TvRemixClient
from engine.score import score_result
from ingest import filings


def _iso(nse_date: str) -> str:
    return filings._iso_date(nse_date)


def _row(store_row) -> dict | None:
    return dict(store_row) if store_row is not None else None


def _forward_returns(tv: TvRemixClient, tv_sym: str, broadcast_dt: str,
                     horizons: list[int]) -> dict[int, float] | None:
    """Close-to-close % returns H trading days after the first session
    following the broadcast."""
    try:
        bars = tv.get_ohlcv(tv_sym, "1D", bars=300)
    except Exception:
        return None
    # bars carry epoch-seconds 't' and o/h/l/c/v keys
    dates = [dt.datetime.utcfromtimestamp(b["t"]).date().isoformat()
             for b in bars if b.get("t")]
    if not dates:
        return None
    b_date = broadcast_dt[:10]
    # first bar strictly after the broadcast date (results usually post-close)
    i0 = bisect.bisect_right(dates, b_date)
    if i0 >= len(bars):
        return None
    base = bars[i0 - 1].get("c") if i0 > 0 else bars[i0].get("o")
    if not base:
        return None
    out = {}
    for h in horizons:
        j = i0 + h - 1
        if j < len(bars) and bars[j].get("c"):
            out[h] = (bars[j]["c"] - base) / base * 100.0
    return out or None


def run(limit: int | None = None, db_path: str = "data/backtest.db") -> dict:
    nse, tv = NseClient(), TvRemixClient()
    store = Store(db_path)
    lots = fno_lots()
    codes = sorted(lots)[:limit] if limit else sorted(lots)
    bt_quarters = [_iso(q) for q in config.BACKTEST_QUARTERS]

    records: list[dict] = []
    for n, code in enumerate(codes, 1):
        print(f"[{n}/{len(codes)}] {code}", file=sys.stderr)
        try:
            symbol_filings = filings.fetch_symbol_filings(nse, code)
        except Exception as exc:
            print(f"  skip: {exc}", file=sys.stderr)
            continue
        for qe in bt_quarters:
            rows = [f for f in symbol_filings if f["qe_date"] == qe]
            if not rows:
                continue
            parsed = None
            for f in rows:                       # consolidated overwrites standalone
                parsed = filings.ingest_filing(nse, store, f) or parsed
            if not parsed:
                continue
            filings.backfill_history(nse, store, code, n_quarters=4, before_qe=qe)

            quarters = store.quarters_for(code)
            by_qe = {q["qe_date"]: dict(q) for q in quarters}
            cur = by_qe.get(qe)
            if not cur:
                continue
            older = sorted((d for d in by_qe if d < qe), reverse=True)
            prev1 = by_qe.get(older[0]) if older else None
            prev2 = by_qe.get(older[1]) if len(older) > 1 else None
            yoy_date = f"{int(qe[:4]) - 1}{qe[4:]}"
            yoy = by_qe.get(yoy_date)

            result = score_result(cur, prev1, prev2, yoy, consensus=None)
            broadcast = rows[0]["broadcast_dt"] or f"{qe}T18:00:00"
            fwd = _forward_returns(tv, to_tv(code), broadcast,
                                   config.BACKTEST_HORIZONS)
            records.append({
                "symbol": code, "qe_date": qe, "score": result.score,
                "broadcast": broadcast, "fwd": fwd,
            })
            time.sleep(0.3)                      # be polite to NSE

    return summarise(records)


def summarise(records: list[dict]) -> dict:
    scored = [r for r in records if r["fwd"]]
    out: dict = {
        "note": ("Fundamentals-only weighting — historical consensus is not "
                 "retrievable, so live scores (which add surprise components) "
                 "are not directly comparable."),
        "n_results": len(records), "n_with_returns": len(scored),
        "bands": {}, "deciles": [],
    }
    bands = [("HIGH", 60, 999), ("MEDIUM", 35, 60), ("LOW", 15, 35),
             ("NEUTRAL", 0, 15)]
    for h in config.BACKTEST_HORIZONS:
        for name, floor, ceil in bands:
            sel = [r for r in scored
                   if floor <= abs(r["score"]) < ceil and h in r["fwd"]]
            if not sel:
                continue
            # directional return: sign of score × forward return
            dirret = [ (1 if r["score"] > 0 else -1) * r["fwd"][h] for r in sel]
            key = f"{name}_T+{h}"
            out["bands"][key] = {
                "n": len(sel),
                "avg_directional_ret_pct": round(sum(dirret) / len(dirret), 2),
                "hit_rate": round(sum(1 for x in dirret if x > 0) / len(dirret), 2),
            }
    # decile monotonicity on T+5
    h = 5
    with_h = sorted((r for r in scored if h in r["fwd"]), key=lambda r: r["score"])
    if len(with_h) >= 10:
        step = len(with_h) / 10
        for d in range(10):
            chunk = with_h[int(d * step):int((d + 1) * step)]
            out["deciles"].append({
                "decile": d + 1,
                "avg_score": round(sum(r["score"] for r in chunk) / len(chunk), 1),
                "avg_ret_T+5": round(sum(r["fwd"][h] for r in chunk) / len(chunk), 2),
            })
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None,
                    help="only the first N symbols (for a quick pass)")
    args = ap.parse_args()
    summary = run(limit=args.limit)
    print(json.dumps(summary, indent=2))
