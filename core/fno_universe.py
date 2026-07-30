"""
NSE F&O (Futures & Options) stock universe — auto-refreshed, with lot sizes.

Ported from Kronos 2/fno_dashboard/fno_universe.py; extended to retain the
market lot per symbol (needed for position sizing) and to expose both the
NSE code and the TradingView symbol.

Primary source: NSE's official derivatives market-lots file
    https://nsearchives.nseindia.com/content/fo/fo_mktlots.csv
Fallback chain: today's cache -> live NSE fetch -> bundled static list.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
import os

import requests

_CSV_URL = "https://nsearchives.nseindia.com/content/fo/fo_mktlots.csv"
_MARKER = "Derivatives on Individual Securities"
_CACHE = os.path.join(os.path.dirname(__file__), "..", "data", "fno_cache.json")
_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
       "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36")


def to_tv(nse_code: str) -> str:
    """Map an NSE symbol code to TradingView format. '-' -> '_', '&' kept."""
    return "NSE:" + nse_code.strip().upper().replace("-", "_")


def _parse_csv(text: str) -> dict[str, int]:
    """Return {NSE code: lot size} for the individual-securities section."""
    rows = list(csv.reader(io.StringIO(text)))
    start = None
    for i, r in enumerate(rows):
        if r and _MARKER in r[0]:
            start = i + 1
            break
    if start is None:
        raise ValueError("F&O CSV format changed: marker row not found")
    lots: dict[str, int] = {}
    for r in rows[start:]:
        if len(r) < 3 or not r[1].strip():
            continue
        code = r[1].strip().upper()
        try:
            lots[code] = int(r[2].strip())
        except ValueError:
            lots[code] = 0     # keep the symbol even if the lot cell is odd
    if len(lots) < 100:                      # sanity: real list is ~180-220
        raise ValueError(f"Parsed only {len(lots)} F&O symbols — looks wrong")
    return lots


def _fetch_from_nse(timeout: int = 20) -> dict[str, int]:
    headers = {"User-Agent": _UA, "Accept": "text/csv,*/*"}
    resp = requests.get(_CSV_URL, headers=headers, timeout=timeout)
    resp.raise_for_status()
    return _parse_csv(resp.text)


def _read_cache() -> dict[str, int] | None:
    try:
        with open(_CACHE) as fh:
            blob = json.load(fh)
        if blob.get("date") == dt.date.today().isoformat() and blob.get("lots"):
            return dict(blob["lots"])
    except Exception:
        pass
    return None


def _write_cache(lots: dict[str, int]) -> None:
    try:
        os.makedirs(os.path.dirname(os.path.abspath(_CACHE)), exist_ok=True)
        with open(_CACHE, "w") as fh:
            json.dump({"date": dt.date.today().isoformat(), "lots": lots}, fh)
    except Exception:
        pass


_source = "unknown"


def fno_lots(force_refresh: bool = False) -> dict[str, int]:
    """Return {NSE code: lot size} for today's F&O universe."""
    global _source
    if not force_refresh:
        cached = _read_cache()
        if cached:
            _source = "NSE fo_mktlots.csv (cached today)"
            return cached
    try:
        lots = _fetch_from_nse()
        _write_cache(lots)
        _source = "NSE fo_mktlots.csv (live)"
        return lots
    except Exception:
        _source = "bundled fallback list (NSE fetch failed; lot sizes unknown)"
        return {c: 0 for c in _FALLBACK_CODES}


def fno_codes(force_refresh: bool = False) -> list[str]:
    """NSE codes of the F&O universe."""
    return sorted(fno_lots(force_refresh))


def fno_symbols(force_refresh: bool = False) -> list[str]:
    """TradingView symbols of the F&O universe."""
    return [to_tv(c) for c in fno_codes(force_refresh)]


def universe_source() -> str:
    """Human-readable note about where the current universe came from."""
    return _source


# --------------------------------------------------------------------------- #
# Static fallback — used only if the NSE fetch fails. Editable.
_FALLBACK_CODES: list[str] = [
    "AXISBANK", "HDFCBANK", "ICICIBANK", "KOTAKBANK", "SBIN", "INDUSINDBK",
    "BANKBARODA", "PNB", "FEDERALBNK", "IDFCFIRSTB", "AUBANK", "BANDHANBNK",
    "BAJFINANCE", "BAJAJFINSV", "SBICARD", "CHOLAFIN", "SHRIRAMFIN", "MUTHOOTFIN",
    "LICHSGFIN", "PFC", "RECLTD", "HDFCLIFE", "SBILIFE", "ICICIPRULI",
    "ICICIGI", "HDFCAMC", "ABCAPITAL", "M&MFIN", "MANAPPURAM", "IEX", "BSE", "ANGELONE",
    "TCS", "INFY", "WIPRO", "HCLTECH", "TECHM", "MPHASIS", "PERSISTENT", "COFORGE", "LTTS",
    "MARUTI", "TMPV", "TMCV", "M&M", "BAJAJ-AUTO", "HEROMOTOCO", "EICHERMOT",
    "ASHOKLEY", "TVSMOTOR", "BOSCHLTD", "BHARATFORG", "MOTHERSON", "BALKRISIND",
    "MRF", "APOLLOTYRE", "TIINDIA",
    "RELIANCE", "ONGC", "IOC", "BPCL", "HINDPETRO", "GAIL", "PETRONET", "OIL", "IGL",
    "GUJGASLTD", "ATGL", "POWERGRID", "NTPC", "TATAPOWER", "ADANIENSOL", "ADANIGREEN",
    "ADANIPOWER", "JSWENERGY", "NHPC", "SJVN",
    "TATASTEEL", "JSWSTEEL", "HINDALCO", "VEDL", "JINDALSTEL", "SAIL", "NMDC",
    "NATIONALUM", "HINDZINC", "APLAPOLLO", "JSL",
    "SUNPHARMA", "DRREDDY", "CIPLA", "DIVISLAB", "AUROPHARMA", "LUPIN", "ALKEM",
    "BIOCON", "ZYDUSLIFE", "TORNTPHARM", "GLENMARK", "LAURUSLABS", "APOLLOHOSP",
    "MAXHEALTH", "FORTIS", "SYNGENE", "MANKIND", "PPLPHARMA",
    "HINDUNILVR", "ITC", "NESTLEIND", "BRITANNIA", "DABUR", "MARICO", "GODREJCP",
    "COLPAL", "TATACONSUM", "UBL", "VBL", "PGHH", "PATANJALI",
    "AARTIIND", "SRF", "PIIND", "DEEPAKNTR", "NAVINFLUOR", "TATACHEM", "UPL",
    "GNFC", "ATUL", "SUMICHEM", "VINATIORGA", "FLUOROCHEM", "CHAMBLFERT",
    "COROMANDEL", "PIDILITIND",
    "ULTRACEMCO", "GRASIM", "SHREECEM", "AMBUJACEM", "ACC", "DALBHARAT",
    "LT", "ADANIPORTS", "ADANIENT", "DLF", "GODREJPROP", "OBEROIRLTY",
    "LODHA", "PRESTIGE", "NBCC", "IRB",
    "TITAN", "ASIANPAINT", "BERGEPAINT", "HAVELLS", "VOLTAS", "DIXON", "CROMPTON",
    "POLYCAB", "KEI", "TRENT", "DMART", "ABFRL", "PAGEIND", "ASTRAL", "KAJARIACER",
    "BATAINDIA", "JUBLFOOD", "INDHOTEL", "NYKAA", "ETERNAL",
    "BHARTIARTL", "IDEA", "INDUSTOWER", "TATACOMM", "NAUKRI", "PAYTM", "POLICYBZR",
    "ABB", "SIEMENS", "BHEL", "BEL", "HAL", "CGPOWER", "BDL", "MAZDOCK",
    "CUMMINSIND", "THERMAX", "SUPREMEIND", "AIAENG", "OFSS",
    "GMRAIRPORT", "CONCOR", "CANBK", "IRCTC", "IRFC", "DELHIVERY", "INDIGO",
    "RAMCOCEM", "ESCORTS", "HINDCOPPER", "SONACOMS", "CESC",
]
