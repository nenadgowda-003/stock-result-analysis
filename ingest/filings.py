"""
Detect and ingest quarterly-result filings from NSE's Integrated Filing feed.

Primary detector: per-symbol polling of
    api/integrated-filing-results?index=equities&symbol=<SYM>
(the unfiltered range query caps at 20 rows, so it is only a safety net).

Each result files twice (standalone + consolidated); the caller waits a settle
window and prefers Consolidated. `type_Sub == "Revision"` re-triggers processing.
"""
from __future__ import annotations

import datetime as dt
from typing import Any

from core.nse_client import NseClient
from core.store import Store
from ingest import xbrl

_API = "api/integrated-filing-results"

_MONTHS = {m: i + 1 for i, m in enumerate(
    ["JAN", "FEB", "MAR", "APR", "MAY", "JUN",
     "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"])}


def _iso_date(nse_date: str) -> str:
    """'30-JUN-2026' / '30-Jul-2026' -> '2026-06-30'."""
    d, m, y = nse_date.strip().split("-")
    return f"{y}-{_MONTHS[m.upper()]:02d}-{int(d):02d}"


def _iso_dt(nse_dt: str | None) -> str | None:
    """'30-Jul-2026 22:41:04' -> '2026-07-30T22:41:04'."""
    if not nse_dt:
        return None
    parts = nse_dt.strip().split(" ", 1)
    date = _iso_date(parts[0])
    return f"{date}T{parts[1]}" if len(parts) == 2 else date


def _normalise(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "seq_id": str(row["seq_Id"]),
        "symbol": row["symbol"],
        "qe_date": _iso_date(row["qe_Date"]),
        "type": row["type"],
        "type_sub": row.get("type_Sub"),
        "consolidated": row.get("consolidated"),
        "broadcast_dt": _iso_dt(row.get("broadcast_Date")),
        "xbrl_url": row.get("xbrl"),
    }


def fetch_symbol_filings(nse: NseClient, symbol: str) -> list[dict[str, Any]]:
    """All Financials filings NSE returns for one symbol, newest first."""
    res = nse.get_json(_API, {"index": "equities", "symbol": symbol})
    rows = res.get("data", res) if isinstance(res, dict) else res
    out = [_normalise(r) for r in rows or []
           if "Financials" in (r.get("type") or "") and r.get("xbrl")]
    out.sort(key=lambda r: r["broadcast_dt"] or "", reverse=True)
    return out


def fetch_range_filings(nse: NseClient, from_date: dt.date,
                        to_date: dt.date) -> list[dict[str, Any]]:
    """Safety-net sweep. NSE caps this at 20 rows regardless of range."""
    res = nse.get_json(_API, {
        "index": "equities",
        "from_date": from_date.strftime("%d-%m-%Y"),
        "to_date": to_date.strftime("%d-%m-%Y"),
    })
    rows = res.get("data", res) if isinstance(res, dict) else res
    return [_normalise(r) for r in rows or []
            if "Financials" in (r.get("type") or "") and r.get("xbrl")]


def new_filings(store: Store, filings: list[dict[str, Any]],
                qe_date: str | None = None) -> list[dict[str, Any]]:
    """Filter to unseen seq_ids (optionally for one quarter-end)."""
    fresh = [f for f in filings if not store.seen_filing(f["seq_id"])]
    if qe_date:
        fresh = [f for f in fresh if f["qe_date"] == qe_date]
    return fresh


def ingest_filing(nse: NseClient, store: Store,
                  filing: dict[str, Any]) -> dict[str, Any] | None:
    """Download + parse one filing's XBRL, persist filing + quarter rows.

    Returns the parsed quarter row, or None if the XBRL was unusable.
    """
    store.upsert_filing(filing)
    try:
        raw = nse.get_file(filing["xbrl_url"])
        parsed = xbrl.parse_filing(raw)
    except Exception:
        return None
    row = xbrl.to_quarter_row(parsed)
    if not row["symbol"] or not row["qe_date"] or row["revenue"] is None:
        return None
    store.upsert_quarter(row)
    store.mark_processed(filing["seq_id"])
    return row


def backfill_history(nse: NseClient, store: Store, symbol: str,
                     n_quarters: int = 2, before_qe: str | None = None) -> int:
    """Ingest up to `n_quarters` prior-quarter filings for `symbol`.

    Used both live (context for scoring) and by the backtest. Returns the
    number of quarters ingested.
    """
    filings = fetch_symbol_filings(nse, symbol)
    if before_qe:
        filings = [f for f in filings if f["qe_date"] < before_qe]
    done: set[str] = set()
    for f in filings:
        if len(done) >= n_quarters:
            break
        # prefer consolidated: process all rows of a qe_date; consolidated
        # overwrites standalone via the quarters PK
        if ingest_filing(nse, store, f):
            done.add(f["qe_date"])
    return len(done)
