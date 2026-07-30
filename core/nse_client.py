"""
Cookie-primed session for NSE's JSON APIs.

NSE blocks bare requests: every api/* call needs the cookies set by a real page
load plus a browser UA and referer. This client primes once, reuses the session,
and re-primes automatically when NSE answers 401/403 or serves HTML where JSON
was expected.
"""
from __future__ import annotations

import time
from typing import Any

import requests

BASE = "https://www.nseindia.com"
_PRIME_PAGE = f"{BASE}/companies-listing/corporate-filings-financial-results"
_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
       "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
_TIMEOUT = 30


class NseError(RuntimeError):
    pass


class NseClient:
    def __init__(self) -> None:
        self._session: requests.Session | None = None

    def _prime(self) -> None:
        s = requests.Session()
        s.headers.update({
            "User-Agent": _UA,
            "Accept-Language": "en-US,en;q=0.9",
        })
        r = s.get(_PRIME_PAGE, timeout=_TIMEOUT)
        r.raise_for_status()
        self._session = s

    def get_json(self, path: str, params: dict[str, Any] | None = None,
                 retries: int = 2) -> Any:
        """GET an api/* path (relative to BASE) and return parsed JSON."""
        last_err: Exception | None = None
        for attempt in range(retries + 1):
            try:
                if self._session is None:
                    self._prime()
                assert self._session is not None
                r = self._session.get(
                    f"{BASE}/{path.lstrip('/')}", params=params, timeout=_TIMEOUT,
                    headers={"Accept": "*/*", "Referer": _PRIME_PAGE,
                             "X-Requested-With": "XMLHttpRequest"})
                if r.status_code in (401, 403):
                    raise NseError(f"NSE {r.status_code} — session expired")
                r.raise_for_status()
                body = r.text.lstrip()
                if body.startswith("<"):     # HTML error page instead of JSON
                    raise NseError("NSE served HTML instead of JSON")
                return r.json()
            except Exception as exc:  # noqa: BLE001
                last_err = exc
                self._session = None         # force reprime
                if attempt < retries:
                    time.sleep(2.0 * (attempt + 1))
        raise NseError(f"{path} failed after {retries + 1} attempts: {last_err}")

    def get_file(self, url: str, retries: int = 2) -> bytes:
        """Download an archives file (e.g. an XBRL instance) with the session."""
        last_err: Exception | None = None
        for attempt in range(retries + 1):
            try:
                if self._session is None:
                    self._prime()
                assert self._session is not None
                r = self._session.get(url, timeout=_TIMEOUT,
                                      headers={"Referer": _PRIME_PAGE})
                r.raise_for_status()
                if r.content.lstrip().startswith(b"<!DOCTYPE html"):
                    raise NseError(f"archives served an HTML error page: {url}")
                return r.content
            except Exception as exc:  # noqa: BLE001
                last_err = exc
                self._session = None
                if attempt < retries:
                    time.sleep(2.0 * (attempt + 1))
        raise NseError(f"{url} failed after {retries + 1} attempts: {last_err}")
