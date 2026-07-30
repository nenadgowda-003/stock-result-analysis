"""All tunables in one place: scoring weights, thresholds, poll cadence, risk."""
from __future__ import annotations

# ---------------------------------------------------------------- scoring
# Component weights (renormalised when a component is unavailable).
WEIGHTS = {
    "revenue_growth": 20,   # YoY + QoQ revenue, NSE
    "pat_growth": 25,       # YoY + QoQ PAT, NSE
    "margin_delta": 20,     # EBITDA margin bps vs last 2 quarters, NSE derived
    "eps_surprise": 20,     # NSE actual vs tvremix consensus
    "revenue_surprise": 15, # NSE actual vs tvremix consensus
}

# Growth (%) that maps to a full +/-1 component score (linear, clamped).
FULL_SCORE_GROWTH_PCT = {
    "revenue_yoy": 20.0,
    "revenue_qoq": 8.0,
    "pat_yoy": 30.0,
    "pat_qoq": 12.0,
}
FULL_SCORE_MARGIN_BPS = 300.0      # EBITDA margin delta for full component score
FULL_SCORE_SURPRISE_PCT = 8.0      # beat/miss vs consensus for full component score

# Score modifiers
EXCEPTIONAL_ITEMS_DAMP = 0.7       # multiplier when |exceptional| > 10% of |PBT|
STANDALONE_ONLY_DAMP = 0.85        # multiplier when only standalone filing available
TREND_AMPLIFY = 1.15               # 2-quarter acceleration in score's direction

# ---------------------------------------------------------------- calls
NEUTRAL_BAND = 15                  # |score| below this -> NO-TRADE
CONVICTION_BANDS = [(15, "LOW"), (35, "MEDIUM"), (60, "HIGH")]  # (min |score|, label)
ATR_STOP_MULT = 1.5
TARGET_R_MULT = 2.0
RISK_PER_TRADE_PCT = 1.0           # % of capital risked per trade
CAPITAL = 1_000_000                # INR, for lot sizing
STALE_RESULT_TRADING_DAYS = 1      # suppress calls on results older than this

# Market hours (IST)
MARKET_OPEN = "09:15"
MARKET_CLOSE = "15:30"

# ---------------------------------------------------------------- poller
POLL_SECONDS_PEAK = 120            # 09:15-15:30 and 16:00-23:00 IST
POLL_SECONDS_IDLE = 900
CONSOLIDATED_SETTLE_SECONDS = 90   # wait for consolidated after standalone lands

# ---------------------------------------------------------------- storage
DB_PATH = "data/results.db"
CALLS_DIR = "data/calls"

# ---------------------------------------------------------------- backtest
BACKTEST_QUARTERS = ["31-MAR-2026", "31-DEC-2025"]
BACKTEST_HORIZONS = [1, 5, 20]     # trading days after first post-result session
