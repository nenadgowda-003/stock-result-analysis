# Stock Result Analysis — Indian F&O Result-Day Analyzer

Detects F&O stocks' quarterly results the moment they hit NSE, scores them against
the company's own last 2 quarters + street consensus, and emits directional trading
calls (futures/cash, entry/stop/target, lot-sized). Poller daemon + Streamlit dashboard.

## Standing rules
- Update this file after **every** minor or major change (changelog below).
- Address the user as **Nenad** at the start of every response.
- Run the `ponytail` skill after each build phase (Nenad is installing it).
- Decision-support only — not investment advice. Paper-trade first.

## Data-source facts (probed 2026-07-30 — do not re-derive)
- tvremix `get_earnings_calendar` is **broken for India** (always `[]`). Calendar comes
  from NSE `api/event-calendar?index=equities` + tvremix screener cross-check.
- NSE legacy `api/corporates-financial-results` is a **dead feed** (last data Jan-2025).
- Live results source: NSE `api/integrated-filing-results?index=equities`
  (SEBI Integrated Filing). Per-symbol query (`&symbol=X`) returns filing history incl.
  last 2 quarters. **Range queries cap at 20 rows** → per-symbol polling is structural.
- Each result files twice (standalone + consolidated); prefer Consolidated.
- XBRL: SEBI `in-capmkt:` tags, one quarter per file, absolute INR values.
  Exclude dimensioned contexts (e.g. `OneExpenses1D`) when reading facts.
- NSE needs cookie priming: GET the corporate-filings HTML page with browser UA,
  reuse cookie jar, send `referer`; reprime on 401/403/HTML-instead-of-JSON.
- tvremix consensus: `get_symbol_data` → `earnings_per_share_forecast_fq`,
  `revenue_forecast_fq` (works for NSE). `get_forecasts` nulls INR targets — don't use.
- tvremix quarter history: `*_fq_h` columns (revenue/EPS/net income/EBITDA/gross profit),
  32 quarters, index 0 = latest.
- Most results file after market close (e.g. 19:54, 22:41 IST).

## Decisions
- Standalone project; `tvremix_client.py` + `fno_universe.py` ported from
  `Kronos 2/fno_dashboard/` (kept in sync manually, not imported cross-repo).
- Broker ratings **dropped** (no history available); consensus estimates only.
- Call types: INTRADAY (reaction-confirmed, filed 09:15–15:30 IST) and OVERNIGHT
  (gap plan for next open) — equal weight.
- Backtest replays quarters ending 31-MAR-2026 and 31-DEC-2025, fundamentals-only
  weighting (past consensus unavailable — stated in output).
- SQLite store (`data/results.db`), plain sqlite3, no ORM.
- API key: `.streamlit/secrets.toml` or `TVREMIX_API_KEY` env var.

## Layout
```
config.py                  # all tunables: weights, thresholds, cadence, risk %
core/    tvremix_client.py nse_client.py fno_universe.py store.py
ingest/  calendar.py filings.py xbrl.py consensus.py market.py
engine/  score.py calls.py backtest.py
app/     app.py poller.py notify.py
tests/
```

## Verified reference values (for tests)
- Siyaram Q1 FY27 XBRL (`INTEGRATED_FILING_INDAS_1705754_30072026104106_WEB.xml`):
  revenue 4,456,602,000; PAT 110,110,000; EPS 2.43; period 2026-04-01→2026-06-30.
- INFY consensus: `earnings_per_share_forecast_fq` ≈ 19.17, `revenue_forecast_fq` ≈ 4.848e11.

## Data-shape gotchas (learned in verification)
- `get_ohlcv` bars use short keys `t/o/h/l/c/v`, `t` = epoch seconds; the
  `bars` request arg is not honoured (always ~300 bars returned).
- `get_quotes_batch` quote keys: `price`, `change_percent`, `volume`, ... (no `close`).
- One result → two filings (standalone + consolidated) → must score ONCE per
  symbol/quarter after ingesting both (`app/poller.py::process_result`).
- SMC-clamped stops need a 0.5×ATR minimum distance or levels degenerate
  (stop inside entry zone).
- F&O lot risk often exceeds a ₹10L/1% budget → calls report `0 lots` with the
  required capital in a note; tune CAPITAL / RISK_PER_TRADE_PCT in config.py.

## Deployment
- Public repo: https://github.com/nenadgowda-003/stock-result-analysis
  (account nenadgowda-003, branch `main`, 29 files, no secrets in history).
- Target: Streamlit Community Cloud, **dashboard-only** (Nenad's call, 2026-07-31).
- Streamlit Cloud runs no daemon → `app/poller.py` does NOT run there. The app
  is driven by the sidebar **🔄 Scan now** button (`app/app.py`), which calls
  `poller.refresh_calendar` + `poller.poll_once` inline.
- Cloud data is ephemeral (`data/` gitignored, container FS resets).
- NSE historically blocks cloud IPs (documented in Kronos 2's README). If Scan
  now fails on cloud, run the poller locally and commit `data/results.db`.
- Main file path for Streamlit Cloud: `app/app.py`. Secret: `TVREMIX_API_KEY`.

## Changelog
- 2026-07-30: Project planned; data sources probed and verified; plan approved.
- 2026-07-30: Scaffold created (CLAUDE.md, config.py, requirements.txt, .gitignore).
- 2026-07-30: Core built (tvremix_client + fno_universe ported from Kronos 2;
  nse_client, store new). Ingest built (calendar, filings, xbrl, consensus, market).
- 2026-07-30: Engine built (score, calls, backtest). App built (poller, notify,
  Streamlit dashboard). 17 unit tests green (XBRL fixture = Siyaram Q1 FY27).
- 2026-07-30: Live E2E dry run: detected 9 real filers (BAJFINANCE, HYUNDAI,
  M&M, MANKIND, MAZDOCK, SWIGGY, TATASTEEL, TORNTPHARM, VEDL), 7 calls +
  2 NO-TRADE. Fixed: OHLCV short keys, duplicate standalone/consolidated calls,
  degenerate SMC stop clamp, 0-lot sizing note. README written.
- 2026-07-30: `ponytail` skill still not installed — cleanup pass pending its arrival.
- 2026-07-30: Local hosting: .venv created (streamlit 1.60.0), tvremix key in
  .streamlit/secrets.toml (gitignored), dashboard serving at
  http://localhost:8501 (`.venv/bin/streamlit run app/app.py`).
- 2026-07-31: Deployment prep: git repo initialised, initial commit (29 files,
  secret-audited — real tvr_ key lives only in gitignored .streamlit/secrets.toml).
  Added sidebar "🔄 Scan now" button so the cloud app can populate itself
  without a daemon; empty-state messages now point to it. Verified a fresh
  `git clone` runs the app script end-to-end and creates data/results.db lazily.
  README gained a Streamlit Cloud deploy section with its limitations.
- 2026-07-30: Fix: sqlite connections now use check_same_thread=False —
  Streamlit's cached Store is shared across script-run threads (reads only;
  the poller process has its own connection, so this is safe).
- 2026-07-30: Backtest validated on a 15-symbol sample: 30 results replayed
  across 31-MAR-2026 + 31-DEC-2025, HIGH band T+1 hit rate 0.73 (n=11 — too
  small to be meaningful; full-universe run pending). Summary →
  data/backtest_summary.json, shown in the dashboard's Backtest tab.
