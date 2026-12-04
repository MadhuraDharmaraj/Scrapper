"""Shared polite HTTP session: random pauses, rotating user agents, backoff."""
from __future__ import annotations

import os
import random
import threading
import time

import requests

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_6) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.6 Safari/605.1.15",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:132.0) Gecko/20100101 Firefox/132.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
]

_local = threading.local()
PAUSE = (1.5, 3.5)
if os.environ.get("SCRAPER_FAST"):  # tests
    PAUSE = (0.0, 0.0)


def session() -> requests.Session:
    s = getattr(_local, "s", None)
    if s is None:
        s = requests.Session()
        _local.s = s
    return s


def _request(method: str, url: str, retries: int = 3, timeout: int = 30, **kw) -> requests.Response:
    headers = {"User-Agent": random.choice(USER_AGENTS), "Accept-Language": "en-GB,en;q=0.9"}
    headers.update(kw.pop("headers", {}) or {})
    delay = 4.0
    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        time.sleep(random.uniform(*PAUSE))
        try:
            r = session().request(method, url, headers=headers, timeout=timeout, **kw)
        except requests.RequestException as e:
            last_exc = e
            if attempt == retries:
                raise
            time.sleep(delay)
            delay *= 2
            continue
        if r.status_code == 429 or r.status_code >= 500:
            if attempt == retries:
                r.raise_for_status()
            ra = r.headers.get("Retry-After", "")
            wait = float(ra) if ra.isdigit() else delay
            time.sleep(min(wait, 60))
            delay *= 2
            continue
        return r
    if last_exc:
        raise last_exc
    raise RuntimeError("unreachable")


def polite_get(url: str, **kw) -> requests.Response:
    return _request("GET", url, **kw)


def polite_post(url: str, **kw) -> requests.Response:
    return _request("POST", url, **kw)
