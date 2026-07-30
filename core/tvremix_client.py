"""
Standalone client for the tvremix TradingView MCP server.

Talks to the HTTP MCP endpoint directly via JSON-RPC 2.0 (stateless tool calls),
so it runs completely independently of Claude / any MCP host.
Ported from Kronos 2/fno_dashboard/tvremix_client.py; result-engine wrappers added.

The API key is read from (in order):
  1. st.secrets["TVREMIX_API_KEY"]   (Streamlit Cloud / .streamlit/secrets.toml)
  2. env var TVREMIX_API_KEY
"""
from __future__ import annotations

import json
import os
import time
from typing import Any

import requests

MCP_URL = "https://tvremix.xyz/api/mcp/v1"
_TIMEOUT = 60


def _clean_key(key: str) -> str:
    """Tolerate common paste mistakes: surrounding quotes/space, 'Bearer ' prefix."""
    key = key.strip().strip('"').strip("'").strip()
    if key.lower().startswith("bearer "):
        key = key[7:].strip()
    return key


def _key_from_secrets_file() -> str | None:
    """Read TVREMIX_API_KEY from .streamlit/secrets.toml (for local/CLI runs
    outside Streamlit). Minimal parser — no tomllib dependency."""
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        ".streamlit", "secrets.toml")
    try:
        with open(path) as fh:
            for line in fh:
                line = line.strip()
                if line.startswith("TVREMIX_API_KEY") and "=" in line:
                    return line.split("=", 1)[1].strip()
    except Exception:
        pass
    return None


def _get_api_key() -> str:
    try:
        import streamlit as st  # noqa: WPS433
        key = st.secrets.get("TVREMIX_API_KEY")  # type: ignore[attr-defined]
        if key:
            return _clean_key(str(key))
    except Exception:
        pass
    key = os.getenv("TVREMIX_API_KEY") or _key_from_secrets_file()
    if not key:
        raise RuntimeError(
            "TVREMIX_API_KEY not set. Add it to .streamlit/secrets.toml or "
            "export TVREMIX_API_KEY."
        )
    return _clean_key(key)


class TvRemixError(RuntimeError):
    pass


class RateLimited(TvRemixError):
    """TradingView scanner returned 429 / Too Many Requests."""


class AuthError(TvRemixError):
    """API key missing or rejected (401)."""


class TvRemixClient:
    """Minimal JSON-RPC client for the tvremix MCP server."""

    def __init__(self, api_key: str | None = None, url: str = MCP_URL):
        self.url = url
        self.api_key = api_key or _get_api_key()
        self._id = 0
        self._session = requests.Session()
        self._session.headers.update({
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        })

    def call(self, tool: str, arguments: dict[str, Any] | None = None,
             retries: int = 2) -> Any:
        """Call an MCP tool; return its parsed data payload."""
        self._id += 1
        body = {
            "jsonrpc": "2.0",
            "id": self._id,
            "method": "tools/call",
            "params": {"name": tool, "arguments": arguments or {}},
        }
        last_err: Exception | None = None
        for attempt in range(retries + 1):
            try:
                resp = self._session.post(self.url, json=body, timeout=_TIMEOUT)
                text = resp.text
                if resp.status_code == 429 or "Too Many Requests" in text:
                    raise RateLimited(f"{tool}: TradingView scanner rate-limited (429)")
                if resp.status_code == 401:
                    raise AuthError("401 Unauthorized — the API key was rejected.")
                resp.raise_for_status()
                payload = resp.json()
                if "error" in payload:
                    raise TvRemixError(f"{tool}: {payload['error']}")
                result = payload.get("result", {})
                if result.get("isError"):
                    raise TvRemixError(f"{tool} returned isError=true")
                # Prefer structured content; fall back to text content.
                if "structuredContent" in result:
                    return result["structuredContent"]
                content = result.get("content", [])
                if content and content[0].get("type") == "text":
                    return json.loads(content[0]["text"])
                return result
            except AuthError:
                raise            # don't retry a rejected key
            except Exception as exc:  # noqa: BLE001
                last_err = exc
                if attempt < retries:
                    # back off harder on rate limits
                    base = 6.0 if isinstance(exc, RateLimited) else 1.2
                    time.sleep(base * (attempt + 1))
        if isinstance(last_err, RateLimited):
            raise RateLimited(
                f"{tool}: TradingView scanner is rate-limiting (429). "
                "Wait ~1–2 minutes and try again."
            )
        raise TvRemixError(f"{tool} failed after {retries + 1} attempts: {last_err}")

    # ----- convenience wrappers (unwrap the {"success","data"} envelope) -----
    @staticmethod
    def _data(res: Any) -> Any:
        if isinstance(res, dict) and "data" in res:
            return res["data"]
        return res

    def get_quotes_batch(self, symbols: list[str]) -> dict[str, Any]:
        # The batch endpoint caps at 50 symbols and hides upstream 429s as an
        # empty result. Extract only the symbol->quote map; retry while empty.
        for attempt in range(3):
            res = self.call("get_quotes_batch", {"symbols": symbols})
            data = res.get("data") if isinstance(res, dict) else None
            if isinstance(data, dict) and data:
                return {k: v for k, v in data.items() if isinstance(v, dict)}
            if attempt < 2:
                time.sleep(6.0 * (attempt + 1))
        return {}

    def get_symbol_data(self, symbol: str, columns: list[str]) -> dict[str, Any]:
        """Raw scanner columns — the reliable path for consensus/forecast fields
        on NSE symbols (get_forecasts nulls INR price targets)."""
        return self._data(self.call("get_symbol_data",
                                    {"symbol": symbol, "columns": columns})) or {}

    def run_screener(self, market: str = "india", filters: list | None = None,
                     sort_by: str = "market_cap_basic", sort_order: str = "desc",
                     limit: int = 300, columns: list[str] | None = None) -> list[dict]:
        res = self._data(self.call("run_screener", {
            "market": market, "filters": filters, "sort_by": sort_by,
            "sort_order": sort_order, "limit": limit, "columns": columns,
        }))
        return (res or {}).get("results", [])

    def get_ohlcv(self, symbol: str, interval: str = "1D",
                  bars: int = 120) -> list[dict]:
        res = self._data(self.call("get_ohlcv", {
            "symbol": symbol, "interval": interval, "bars": bars,
        }))
        if isinstance(res, dict):
            return res.get("bars") or res.get("candles") or []
        return res or []

    def get_technicals(self, symbol: str, interval: str = "1D") -> dict[str, Any]:
        return self._data(self.call("get_technicals",
                                    {"symbol": symbol, "interval": interval})) or {}

    def analyze_smc(self, symbol: str, interval: str = "1D") -> dict[str, Any]:
        return self._data(self.call("analyze_smc_tool",
                                    {"symbol": symbol, "interval": interval})) or {}

    def get_news(self, symbol: str, limit: int = 5) -> list[dict]:
        res = self._data(self.call("get_news", {"symbol": symbol, "limit": limit}))
        return (res or {}).get("headlines", [])
