"""SQLite persistence — plain sqlite3, no ORM. One connection per Store."""
from __future__ import annotations

import datetime as dt
import json
import os
import sqlite3
from typing import Any

import config

_SCHEMA = """
CREATE TABLE IF NOT EXISTS filings (
    seq_id       TEXT PRIMARY KEY,
    symbol       TEXT NOT NULL,
    qe_date      TEXT NOT NULL,          -- ISO yyyy-mm-dd
    type         TEXT NOT NULL,
    type_sub     TEXT,
    consolidated TEXT,
    broadcast_dt TEXT,                   -- ISO datetime
    xbrl_url     TEXT,
    processed_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_filings_symbol ON filings(symbol, qe_date);

CREATE TABLE IF NOT EXISTS quarters (
    symbol        TEXT NOT NULL,
    qe_date       TEXT NOT NULL,
    consolidated  TEXT NOT NULL,
    revenue       REAL, other_income REAL, total_income REAL, expenses REAL,
    employee_cost REAL, finance_cost REAL, depreciation REAL,
    pbt REAL, exceptional REAL, tax REAL, pat REAL,
    eps_basic REAL, eps_diluted REAL, ebitda_derived REAL,
    notes_text    TEXT,
    source        TEXT DEFAULT 'nse',    -- 'nse' | 'tvremix'
    PRIMARY KEY (symbol, qe_date, consolidated)
);

CREATE TABLE IF NOT EXISTS consensus (
    symbol            TEXT NOT NULL,
    qe_date           TEXT NOT NULL,
    eps_forecast      REAL, rev_forecast REAL,
    eps_forecast_next REAL, rev_forecast_next REAL,
    sector TEXT, industry TEXT, market_cap REAL,
    captured_at       TEXT,
    PRIMARY KEY (symbol, qe_date)
);

CREATE TABLE IF NOT EXISTS calls (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol       TEXT NOT NULL,
    qe_date      TEXT NOT NULL,
    call_type    TEXT NOT NULL,          -- INTRADAY | OVERNIGHT
    direction    TEXT NOT NULL,          -- LONG | SHORT | NO-TRADE
    conviction   TEXT,
    score        REAL,
    score_detail TEXT,                   -- JSON component breakdown
    entry_low REAL, entry_high REAL, stop REAL, target REAL,
    lot_size INTEGER, lots INTEGER,
    amended      INTEGER DEFAULT 0,
    generated_at TEXT,
    outcome_t1 REAL, outcome_t5 REAL, outcome_t20 REAL
);

CREATE TABLE IF NOT EXISTS calendar (
    trading_date TEXT NOT NULL,
    symbol       TEXT NOT NULL,
    source       TEXT NOT NULL,          -- 'nse' | 'tvremix'
    purpose      TEXT,
    confirmed_at TEXT,
    PRIMARY KEY (trading_date, symbol, source)
);
"""


class Store:
    def __init__(self, path: str | None = None) -> None:
        path = path or config.DB_PATH
        if path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        # check_same_thread=False: Streamlit reuses the cached Store across
        # script-run threads. Fine for our use — the dashboard only reads,
        # and the poller (a separate process) has its own connection.
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(_SCHEMA)

    # ------------------------------------------------------------- filings
    def seen_filing(self, seq_id: str) -> bool:
        row = self.db.execute("SELECT 1 FROM filings WHERE seq_id=?",
                              (seq_id,)).fetchone()
        return row is not None

    def upsert_filing(self, f: dict[str, Any]) -> None:
        self.db.execute(
            """INSERT OR REPLACE INTO filings
               (seq_id, symbol, qe_date, type, type_sub, consolidated,
                broadcast_dt, xbrl_url, processed_at)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (f["seq_id"], f["symbol"], f["qe_date"], f["type"], f.get("type_sub"),
             f.get("consolidated"), f.get("broadcast_dt"), f.get("xbrl_url"),
             f.get("processed_at")))
        self.db.commit()

    def mark_processed(self, seq_id: str) -> None:
        self.db.execute("UPDATE filings SET processed_at=? WHERE seq_id=?",
                        (dt.datetime.now().isoformat(timespec="seconds"), seq_id))
        self.db.commit()

    # ------------------------------------------------------------ quarters
    def upsert_quarter(self, q: dict[str, Any]) -> None:
        cols = ["symbol", "qe_date", "consolidated", "revenue", "other_income",
                "total_income", "expenses", "employee_cost", "finance_cost",
                "depreciation", "pbt", "exceptional", "tax", "pat",
                "eps_basic", "eps_diluted", "ebitda_derived", "notes_text", "source"]
        self.db.execute(
            f"INSERT OR REPLACE INTO quarters ({','.join(cols)}) "
            f"VALUES ({','.join('?' * len(cols))})",
            tuple(q.get(c) for c in cols))
        self.db.commit()

    def quarters_for(self, symbol: str, prefer: str = "Consolidated") -> list[sqlite3.Row]:
        """All stored quarters for a symbol, newest first, one row per qe_date
        (preferring `prefer` nature when both exist)."""
        rows = self.db.execute(
            "SELECT * FROM quarters WHERE symbol=? ORDER BY qe_date DESC",
            (symbol,)).fetchall()
        by_qe: dict[str, sqlite3.Row] = {}
        for r in rows:
            cur = by_qe.get(r["qe_date"])
            if cur is None or (r["consolidated"] == prefer != cur["consolidated"]):
                by_qe[r["qe_date"]] = r
        return [by_qe[k] for k in sorted(by_qe, reverse=True)]

    # ----------------------------------------------------------- consensus
    def upsert_consensus(self, c: dict[str, Any]) -> None:
        cols = ["symbol", "qe_date", "eps_forecast", "rev_forecast",
                "eps_forecast_next", "rev_forecast_next", "sector", "industry",
                "market_cap", "captured_at"]
        self.db.execute(
            f"INSERT OR REPLACE INTO consensus ({','.join(cols)}) "
            f"VALUES ({','.join('?' * len(cols))})",
            tuple(c.get(k) for k in cols))
        self.db.commit()

    def consensus_for(self, symbol: str, qe_date: str) -> sqlite3.Row | None:
        return self.db.execute(
            "SELECT * FROM consensus WHERE symbol=? AND qe_date=?",
            (symbol, qe_date)).fetchone()

    # --------------------------------------------------------------- calls
    def insert_call(self, c: dict[str, Any]) -> int:
        cols = ["symbol", "qe_date", "call_type", "direction", "conviction",
                "score", "score_detail", "entry_low", "entry_high", "stop",
                "target", "lot_size", "lots", "amended", "generated_at"]
        cur = self.db.execute(
            f"INSERT INTO calls ({','.join(cols)}) "
            f"VALUES ({','.join('?' * len(cols))})",
            tuple(json.dumps(c[k]) if k == "score_detail" else c.get(k)
                  for k in cols))
        self.db.commit()
        return int(cur.lastrowid)

    def calls_on(self, date_iso: str) -> list[sqlite3.Row]:
        return self.db.execute(
            "SELECT * FROM calls WHERE generated_at LIKE ? ORDER BY score DESC",
            (f"{date_iso}%",)).fetchall()

    # ------------------------------------------------------------ calendar
    def upsert_calendar(self, trading_date: str, symbol: str, source: str,
                        purpose: str | None = None) -> None:
        self.db.execute(
            """INSERT OR REPLACE INTO calendar
               (trading_date, symbol, source, purpose, confirmed_at)
               VALUES (?,?,?,?,?)""",
            (trading_date, symbol, source, purpose,
             dt.datetime.now().isoformat(timespec="seconds")))
        self.db.commit()

    def calendar_on(self, trading_date: str) -> list[sqlite3.Row]:
        return self.db.execute(
            "SELECT * FROM calendar WHERE trading_date=? ORDER BY symbol",
            (trading_date,)).fetchall()
