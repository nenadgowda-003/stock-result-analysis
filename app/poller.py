"""
Result-day poller daemon.

Morning: refresh the calendar (NSE + tvremix cross-check) and snapshot
consensus for every symbol expected today. Then poll each expected symbol's
Integrated Filing feed; on a fresh Financials filing for the current quarter:
parse → backfill history → score → build call → persist → notify.

Run:  python -m app.poller             # daemon
      python -m app.poller --once      # single pass (dry run / cron)
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
import time

import config
from core.fno_universe import fno_lots, to_tv
from core.nse_client import NseClient
from core.store import Store
from core.tvremix_client import TvRemixClient
from engine.calls import build_call
from engine.score import score_result
from ingest import calendar, consensus, filings, market
from app.notify import notify


def _log(msg: str) -> None:
    print(f"[{dt.datetime.now():%H:%M:%S}] {msg}", file=sys.stderr)


def _current_qe(today: dt.date) -> str:
    """Quarter-end whose results are being reported now (previous calendar Q)."""
    q_end = dt.date(today.year, 3 * ((today.month - 1) // 3) + 1, 1) - dt.timedelta(days=1)
    return q_end.isoformat()


def refresh_calendar(nse: NseClient, tv: TvRemixClient, store: Store) -> None:
    try:
        n = len(calendar.refresh_from_nse(nse, store))
        _log(f"calendar: {n} F&O result meetings from NSE")
    except Exception as exc:
        _log(f"calendar: NSE refresh failed: {exc}")
    try:
        n = len(calendar.refresh_from_tvremix(tv, store))
        _log(f"calendar: {n} cross-check rows from tvremix")
    except Exception as exc:
        _log(f"calendar: tvremix refresh failed: {exc}")


def snapshot_consensus(tv: TvRemixClient, store: Store,
                       expected: dict[str, dict], qe: str) -> None:
    for code in expected:
        if store.consensus_for(code, qe) is None:
            if consensus.snapshot(tv, store, to_tv(code), code, qe):
                _log(f"consensus snapshotted: {code}")


def process_result(nse: NseClient, tv: TvRemixClient, store: Store,
                   fresh: list[dict], lots: dict[str, int]) -> None:
    """Ingest ALL fresh filings for one symbol/quarter, then score + call ONCE
    (the quarters PK makes the consolidated row the preferred basis)."""
    code, qe = fresh[0]["symbol"], fresh[0]["qe_date"]
    amended = any(f.get("type_sub") == "Revision" for f in fresh)
    ingested = [f for f in fresh if filings.ingest_filing(nse, store, f)]
    if not ingested:
        _log(f"{code}: no usable XBRL among {len(fresh)} filing(s)")
        return
    filings.backfill_history(nse, store, code, n_quarters=4, before_qe=qe)

    by_qe = {q["qe_date"]: dict(q) for q in store.quarters_for(code)}
    older = sorted((d for d in by_qe if d < qe), reverse=True)
    prev1 = by_qe.get(older[0]) if older else None
    prev2 = by_qe.get(older[1]) if len(older) > 1 else None
    yoy = by_qe.get(f"{int(qe[:4]) - 1}{qe[4:]}")
    cons = store.consensus_for(code, qe)

    result = score_result(by_qe[qe], prev1, prev2, yoy,
                          dict(cons) if cons else None)
    ctx = market.context(tv, to_tv(code))
    broadcast = max((f.get("broadcast_dt") or "" for f in ingested)) or None
    filed_at = (dt.datetime.fromisoformat(broadcast) if broadcast
                else dt.datetime.now())
    call = build_call(code, qe, result, ctx, market.reaction(ctx),
                      lots.get(code, 0), filed_at)
    call_row = call.row()
    call_row["amended"] = int(amended)
    store.insert_call(call_row)
    notify(call_row)


def poll_once(nse: NseClient, tv: TvRemixClient, store: Store,
              trading_date: str | None = None) -> int:
    today = trading_date or dt.date.today().isoformat()
    qe = _current_qe(dt.date.fromisoformat(today))
    lots = fno_lots()
    expected = calendar.expected_on(store, today)
    if not expected:
        _log(f"no expected results for {today}")
    snapshot_consensus(tv, store, expected, qe)

    hits = 0
    for code in expected:
        try:
            rows = filings.fetch_symbol_filings(nse, code)
        except Exception as exc:
            _log(f"{code}: filing fetch failed: {exc}")
            continue
        fresh = filings.new_filings(store, rows, qe_date=qe)
        if not fresh:
            continue
        # both natures may be in flight — wait, refetch, prefer consolidated
        if all(f["consolidated"] != "Consolidated" for f in fresh):
            _log(f"{code}: standalone landed; settling "
                 f"{config.CONSOLIDATED_SETTLE_SECONDS}s for consolidated")
            time.sleep(config.CONSOLIDATED_SETTLE_SECONDS)
            try:
                fresh = filings.new_filings(store,
                                            filings.fetch_symbol_filings(nse, code),
                                            qe_date=qe)
            except Exception:
                pass
        process_result(nse, tv, store, fresh, lots)
        hits += 1
        time.sleep(1.0)

    # safety-net sweep (20-row cap — never the sole detector)
    try:
        d = dt.date.fromisoformat(today)
        swept = [f for f in
                 filings.new_filings(store, filings.fetch_range_filings(nse, d, d),
                                     qe_date=qe)
                 if f["symbol"] in lots]
        for code in {f["symbol"] for f in swept}:
            _log(f"sweep caught unexpected filer: {code}")
            process_result(nse, tv, store,
                           [f for f in swept if f["symbol"] == code], lots)
            hits += 1
    except Exception as exc:
        _log(f"sweep failed: {exc}")
    return hits


def _cadence(now: dt.datetime) -> int:
    hm = now.strftime("%H:%M")
    peak = ("09:15" <= hm <= "15:30") or ("16:00" <= hm <= "23:00")
    return config.POLL_SECONDS_PEAK if peak else config.POLL_SECONDS_IDLE


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="single pass and exit")
    ap.add_argument("--date", default=None, help="trading date (ISO), default today")
    args = ap.parse_args()

    nse, tv, store = NseClient(), TvRemixClient(), Store()
    refresh_calendar(nse, tv, store)
    if args.once:
        hits = poll_once(nse, tv, store, args.date)
        _log(f"done — {hits} result(s) processed")
        return

    last_calendar_day = dt.date.today()
    while True:
        try:
            if dt.date.today() != last_calendar_day:
                refresh_calendar(nse, tv, store)
                last_calendar_day = dt.date.today()
            poll_once(nse, tv, store)
        except KeyboardInterrupt:
            raise
        except Exception as exc:  # noqa: BLE001 — daemon must survive
            _log(f"cycle error: {exc}")
        time.sleep(_cadence(dt.datetime.now()))


if __name__ == "__main__":
    main()
