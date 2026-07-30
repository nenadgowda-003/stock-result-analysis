"""
Streamlit dashboard — read-only view over the poller's SQLite store.

Run:  streamlit run app/app.py
Tabs: Today's Calendar · Live Calls · Result Detail · Backtest
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys

import pandas as pd
import streamlit as st

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config                                    # noqa: E402
from core.store import Store                     # noqa: E402
from ingest.calendar import expected_on          # noqa: E402

st.set_page_config(page_title="F&O Result-Day Analyzer", layout="wide")
st.title("Indian F&O Result-Day Analyzer")
st.caption("Decision-support only — not investment advice. Paper-trade first.")


@st.cache_resource
def _store() -> Store:
    return Store()


store = _store()
date = st.sidebar.date_input("Trading date", dt.date.today()).isoformat()
st.sidebar.caption(f"DB: {config.DB_PATH}")

# Streamlit Cloud runs no background daemon, so the dashboard must be able to
# populate itself. Locally this is redundant with `python -m app.poller`.
st.sidebar.divider()
if st.sidebar.button("🔄 Scan now", use_container_width=True,
                     help="Refresh the calendar and process any results "
                          "already filed for the selected date"):
    from core.nse_client import NseClient
    from core.tvremix_client import TvRemixClient
    from app.poller import poll_once, refresh_calendar
    with st.spinner("Refreshing calendar and scanning filings…"):
        try:
            nse, tv = NseClient(), TvRemixClient()
            refresh_calendar(nse, tv, store)
            hits = poll_once(nse, tv, store, date)
            st.sidebar.success(f"Scan complete — {hits} result(s) processed")
        except Exception as exc:                       # noqa: BLE001
            st.sidebar.error(f"Scan failed: {exc}")
            st.sidebar.caption(
                "NSE blocks some cloud hosts. If this persists on Streamlit "
                "Cloud, run the poller locally and commit data/results.db.")
    st.rerun()

tab_cal, tab_calls, tab_detail, tab_bt = st.tabs(
    ["📅 Today's Calendar", "📣 Live Calls", "🔍 Result Detail", "📈 Backtest"])

# ------------------------------------------------------------------ calendar
with tab_cal:
    expected = expected_on(store, date)
    if not expected:
        st.info(f"No F&O results expected on {date}. "
                "Press **🔄 Scan now** in the sidebar to refresh the calendar "
                "(or run `python -m app.poller` locally).")
    else:
        reported = {c["symbol"] for c in store.calls_on(date)}
        rows = [{
            "symbol": sym,
            "sources": " + ".join(sorted(set(e["sources"]))),
            "purpose": e["purpose"] or "",
            "status": "✅ reported" if sym in reported else "⏳ awaited",
            "flag": "" if len(set(e["sources"])) > 1 else "single-source",
        } for sym, e in sorted(expected.items())]
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
        st.caption("single-source = NSE and tvremix disagree on the date "
                   "(NSE is authoritative).")

# --------------------------------------------------------------------- calls
with tab_calls:
    calls = [dict(c) for c in store.calls_on(date)]
    if not calls:
        st.info(f"No calls generated on {date}. Press **🔄 Scan now** to "
                "process any results already filed.")
    for c in calls:
        detail = json.loads(c["score_detail"] or "{}")
        icon = {"LONG": "🟢", "SHORT": "🔴"}.get(c["direction"], "⚪")
        head = f"{icon} {c['symbol']} — {c['direction']} " \
               f"[{c['call_type']}] · score {c['score']}"
        if c["amended"]:
            head += " · AMENDED"
        with st.expander(head, expanded=c["direction"] != "NO-TRADE"):
            if c["direction"] != "NO-TRADE":
                cols = st.columns(5)
                cols[0].metric("Entry", f"{c['entry_low']}–{c['entry_high']}")
                cols[1].metric("Stop", c["stop"])
                cols[2].metric("Target", c["target"])
                cols[3].metric("Lots", f"{c['lots']} × {c['lot_size']}")
                cols[4].metric("Conviction", c["conviction"] or "—")
            comp = detail.get("components", {})
            if comp:
                st.dataframe(pd.DataFrame(comp).T, use_container_width=True)
            for m in detail.get("modifiers", []) + detail.get("notes", []):
                st.caption(f"• {m}")

# -------------------------------------------------------------------- detail
with tab_detail:
    symbols = [r["symbol"] for r in store.db.execute(
        "SELECT DISTINCT symbol FROM quarters ORDER BY symbol")]
    if not symbols:
        st.info("No quarters ingested yet. Press **🔄 Scan now** to ingest "
                "filings for the selected date.")
    else:
        sym = st.selectbox("Symbol", symbols)
        qs = [dict(q) for q in store.quarters_for(sym)][:5]
        if qs:
            df = pd.DataFrame(qs).set_index("qe_date")
            money = ["revenue", "other_income", "expenses", "pbt", "tax",
                     "pat", "ebitda_derived"]
            view = df[[c for c in money if c in df]].div(1e7).round(1)
            view.columns = [f"{c} (₹cr)" for c in view.columns]
            view["EPS (dil)"] = df["eps_diluted"]
            view["nature"] = df["consolidated"]
            st.dataframe(view, use_container_width=True)
            cons = store.consensus_for(sym, qs[0]["qe_date"])
            if cons:
                cons = dict(cons)
                st.markdown(
                    f"**Consensus (captured {cons['captured_at'][:16]})** — "
                    f"EPS est: `{cons['eps_forecast']}` vs actual "
                    f"`{qs[0]['eps_diluted']}` · Revenue est: "
                    f"`{(cons['rev_forecast'] or 0) / 1e7:,.0f} ₹cr` vs actual "
                    f"`{(qs[0]['revenue'] or 0) / 1e7:,.0f} ₹cr`")
            notes = qs[0].get("notes_text")
            if notes:
                with st.expander("Notes to results"):
                    st.write(notes)

# ------------------------------------------------------------------ backtest
with tab_bt:
    bt_path = "data/backtest_summary.json"
    if os.path.exists(bt_path):
        with open(bt_path) as fh:
            summary = json.load(fh)
        st.warning(summary.get("note", ""))
        c1, c2 = st.columns(2)
        c1.metric("Results replayed", summary.get("n_results", 0))
        c2.metric("With forward returns", summary.get("n_with_returns", 0))
        bands = summary.get("bands", {})
        if bands:
            st.subheader("Hit rate by conviction band")
            st.dataframe(pd.DataFrame(bands).T, use_container_width=True)
        deciles = summary.get("deciles", [])
        if deciles:
            st.subheader("Score-decile monotonicity (T+5)")
            ddf = pd.DataFrame(deciles).set_index("decile")
            st.bar_chart(ddf["avg_ret_T+5"])
    else:
        st.info("No backtest summary yet. Run:  "
                "`python -m engine.backtest > data/backtest_summary.json`")
