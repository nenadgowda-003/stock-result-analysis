# Indian F&O Result-Day Analyzer

Detects NSE F&O stocks' quarterly results the moment they hit the exchange
(SEBI Integrated Filing feed), scores them against the company's own last 2
quarters + street consensus, and emits directional trading calls
(futures/cash: entry zone / stop / target, lot-sized). Poller daemon +
Streamlit dashboard.

> **Decision-support only — not investment advice.** Indian F&O is high-risk;
> size to ≤1–2% risk per trade and paper-trade first.

## How it works

1. **Calendar** — NSE board-meeting calendar (authoritative) cross-checked
   against the TradingView screener's `earnings_release_next_date`, filtered
   to the F&O universe (`fo_mktlots.csv`, with lot sizes).
2. **Consensus snapshot** — before the result lands, per-symbol
   EPS/revenue forecasts are captured via tvremix so the benchmark is the
   *pre-result* estimate.
3. **Detection** — per-symbol polling of NSE's Integrated Filing feed
   (the range query caps at 20 rows, so per-symbol is the primary detector).
   Standalone + consolidated both ingest; consolidated preferred.
4. **Scoring** — SEBI XBRL parsed for revenue → EPS; scored −100..+100:
   revenue growth (YoY+QoQ), PAT growth, EBITDA-margin delta vs last 2
   quarters, EPS + revenue surprise vs consensus. Damped for material
   exceptional items / standalone-only; amplified for 2-quarter acceleration.
5. **Calls** — INTRADAY (reaction-confirmed against the live tape) or
   OVERNIGHT (gap plan for next open). Stops from 1.5×ATR clamped to SMC
   levels (min 0.5×ATR), targets at 2R, lots sized to risk budget.

## Run

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .streamlit/secrets.toml.example .streamlit/secrets.toml   # paste tvr_ key
# (or export TVREMIX_API_KEY=tvr_...)

python -m app.poller --once      # single pass (verify wiring)
python -m app.poller             # daemon: poll all day, call on detection
streamlit run app/app.py         # dashboard
python -m engine.backtest --limit 30 > data/backtest_summary.json   # validate
python -m unittest discover tests
```

Optional alerts: set `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID`. macOS
notifications fire automatically. Call sheets land in `data/calls/<date>.json`.

All tunables (weights, bands, ATR multiples, risk %, capital, cadence) live in
`config.py`. If calls show `0 lots`, one lot's risk exceeds your configured
budget — the note on the call states the capital required.

## Layout

| Path | Purpose |
|---|---|
| `config.py` | every tunable |
| `core/` | tvremix JSON-RPC client · cookie-primed NSE client · F&O universe + lots · SQLite store |
| `ingest/` | calendar · filing detection · XBRL parser · consensus snapshot · market context |
| `engine/` | scoring · call construction · backtest |
| `app/` | poller daemon · notifier · Streamlit dashboard |
| `tests/` | XBRL fixture + scoring/call unit tests (no network) |

## Known limits

- Historical consensus is not retrievable → the backtest scores
  fundamentals-only and says so; live calls add the surprise components.
- tvremix `get_earnings_calendar` is broken for India; NSE legacy results API
  is dead — both routed around by design.
- NSE may throttle; the client auto-reprimes cookies and backs off.
