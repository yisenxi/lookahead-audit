"""SEC EDGAR helpers: ticker map + companyfacts, cached on disk."""
from __future__ import annotations

import json
import os
import time

import requests

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"


def user_agent() -> str:
    # SEC asks every client to identify itself; override with $SEC_USER_AGENT.
    return os.environ.get("SEC_USER_AGENT", "lookahead-audit research (contact: local user)")


class SecClient:
    def __init__(self, cache_dir: str | None = None, min_interval: float = 0.2,
                 retries: int = 3, timeout: int = 40):
        self.cache_dir = cache_dir or os.path.join(os.path.expanduser("~"), ".lookahead_audit", "cache")
        self.min_interval = min_interval
        self.retries = retries
        self.timeout = timeout
        self._last = 0.0

    def _get(self, url: str) -> dict:
        last = None
        for attempt in range(self.retries):
            try:
                gap = time.time() - self._last
                if gap < self.min_interval:
                    time.sleep(self.min_interval - gap)
                self._last = time.time()
                resp = requests.get(url, headers={"User-Agent": user_agent(),
                                                  "Accept-Encoding": "gzip, deflate"},
                                    timeout=self.timeout)
                if resp.status_code == 403:
                    raise RuntimeError(
                        "SEC returned 403: set SEC_USER_AGENT to '<name> <email>' "
                        "(SEC requires a descriptive User-Agent with contact info)"
                    )
                resp.raise_for_status()
                return resp.json()
            except RuntimeError:
                raise
            except Exception as exc:  # noqa: BLE001
                last = exc
                time.sleep(1.0 * (attempt + 1))
        raise RuntimeError(f"GET {url} failed: {last}")

    def _cached(self, name: str, url: str) -> dict:
        os.makedirs(self.cache_dir, exist_ok=True)
        path = os.path.join(self.cache_dir, name)
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                return json.load(fh)
        data = self._get(url)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        return data

    def tickers(self) -> dict[str, dict]:
        """ticker -> {'cik': int, 'title': str}."""
        raw = self._cached("company_tickers.json", TICKERS_URL)
        out = {}
        for v in raw.values():
            t = str(v.get("ticker", "")).upper()
            if t:
                out[t] = {"cik": int(v["cik_str"]), "title": v.get("title", t)}
        return out

    def companyfacts(self, cik: int) -> dict:
        return self._cached(f"companyfacts_{cik:010d}.json", FACTS_URL.format(cik=cik))
