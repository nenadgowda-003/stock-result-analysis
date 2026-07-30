"""
Street-consensus snapshot via tvremix raw scanner columns.

Snapshot BEFORE the result lands (poller does it the evening prior / morning of)
so the benchmark is the pre-result estimate, not a post-result restatement.
Only *_forecast_* fields are used for surprise — tvremix's own actuals lag the
filing; NSE XBRL is always the actual.
"""
from __future__ import annotations

import datetime as dt

from core.store import Store
from core.tvremix_client import TvRemixClient

_COLUMNS = [
    "earnings_per_share_fq", "earnings_per_share_forecast_fq",
    "revenue_fq", "revenue_forecast_fq",
    "earnings_per_share_forecast_next_fq", "revenue_forecast_next_fq",
    "sector", "industry", "market_cap_basic",
    "earnings_release_date", "earnings_release_next_date",
]


def snapshot(tv: TvRemixClient, store: Store, tv_symbol: str, nse_code: str,
             qe_date: str) -> dict | None:
    """Capture the current consensus for `nse_code`'s quarter ending `qe_date`.

    The scanner's *_forecast_fq refers to the upcoming/most-recent quarter; the
    caller is responsible for snapshotting before the result is announced.
    """
    try:
        data = tv.get_symbol_data(tv_symbol, _COLUMNS)
    except Exception:
        return None
    if not data:
        return None
    row = {
        "symbol": nse_code,
        "qe_date": qe_date,
        "eps_forecast": data.get("earnings_per_share_forecast_fq"),
        "rev_forecast": data.get("revenue_forecast_fq"),
        "eps_forecast_next": data.get("earnings_per_share_forecast_next_fq"),
        "rev_forecast_next": data.get("revenue_forecast_next_fq"),
        "sector": data.get("sector"),
        "industry": data.get("industry"),
        "market_cap": data.get("market_cap_basic"),
        "captured_at": dt.datetime.now().isoformat(timespec="seconds"),
    }
    store.upsert_consensus(row)
    return row


def tvremix_quarter_history(tv: TvRemixClient, tv_symbol: str) -> dict | None:
    """Fallback quarter history from tvremix *_fq_h arrays (index 0 = latest).

    Used when NSE's per-symbol feed lacks older quarters (pre-2025 regime).
    """
    try:
        return tv.get_symbol_data(tv_symbol, [
            "total_revenue_fq_h", "net_income_fq_h",
            "earnings_per_share_diluted_fq_h", "ebitda_fq_h",
        ]) or None
    except Exception:
        return None
