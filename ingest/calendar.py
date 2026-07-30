"""
Result calendar: which F&O stocks announce results on a given trading date.

Authoritative source: NSE board-meeting calendar (api/event-calendar).
Cross-check: one tvremix screener call (earnings_release_next_date).
Disagreements are recorded from both sources and surfaced, not silently merged.
"""
from __future__ import annotations

import datetime as dt
import re

from core.fno_universe import fno_lots, to_tv
from core.nse_client import NseClient
from core.store import Store
from core.tvremix_client import TvRemixClient

_RESULT_RE = re.compile(r"financial\s+results|quarterly\s+results", re.I)


def refresh_from_nse(nse: NseClient, store: Store) -> list[dict]:
    """Pull the NSE board-meeting calendar, keep F&O result meetings."""
    universe = set(fno_lots())
    rows = nse.get_json("api/event-calendar", {"index": "equities"})
    kept = []
    for r in rows or []:
        sym = (r.get("symbol") or "").upper()
        text = f"{r.get('purpose') or ''} {r.get('bm_desc') or ''}"
        if sym not in universe or not _RESULT_RE.search(text):
            continue
        try:
            date_iso = dt.datetime.strptime(r["date"], "%d-%b-%Y").date().isoformat()
        except (KeyError, ValueError):
            continue
        store.upsert_calendar(date_iso, sym, "nse", (r.get("purpose") or "")[:120])
        kept.append({"symbol": sym, "date": date_iso})
    return kept


def refresh_from_tvremix(tv: TvRemixClient, store: Store,
                         horizon_days: int = 21) -> list[dict]:
    """Screener cross-check: earnings_release_next_date for the F&O universe."""
    universe = set(fno_lots())
    horizon = (dt.date.today() + dt.timedelta(days=horizon_days)).isoformat()
    rows = tv.run_screener(
        market="india", limit=500, sort_by="market_cap_basic",
        columns=["name", "earnings_release_next_date"])
    kept = []
    for r in rows:
        sym = (r.get("name") or "").upper().replace("_", "-")
        nxt = r.get("earnings_release_next_date")
        # screener returns each stock twice (BSE: + NSE:) — calendar PK dedupes
        if sym not in universe or not nxt or not (dt.date.today().isoformat()
                                                  <= nxt <= horizon):
            continue
        store.upsert_calendar(nxt, sym, "tvremix")
        kept.append({"symbol": sym, "date": nxt})
    return kept


def expected_on(store: Store, trading_date: str) -> dict[str, dict]:
    """Symbols expected to report on `trading_date`.

    Returns {symbol: {"sources": [...], "purpose": ...}} — a symbol present in
    only one source is still expected (NSE authoritative), but flagged.
    """
    out: dict[str, dict] = {}
    for row in store.calendar_on(trading_date):
        e = out.setdefault(row["symbol"], {"sources": [], "purpose": None})
        e["sources"].append(row["source"])
        if row["source"] == "nse" and row["purpose"]:
            e["purpose"] = row["purpose"]
    return out


def tv_symbol(nse_code: str) -> str:
    return to_tv(nse_code)
