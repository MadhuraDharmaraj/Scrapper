"""Workday public CXS jobs API. One request at a time (Workday rate-limits hard)."""
from __future__ import annotations

import re
import threading
from datetime import datetime, timedelta, timezone

from ...models import Job
from ...net import polite_get, polite_post

LOCK = threading.Lock()


def posted_from_text(text: str) -> str:
    t = (text or "").lower()
    today = datetime.now(timezone.utc).date()
    if "today" in t:
        return today.isoformat()
    if "yesterday" in t:
        return (today - timedelta(days=1)).isoformat()
    m = re.search(r"(\d+)\+?\s*days?", t)
    if m:
        return (today - timedelta(days=int(m.group(1)))).isoformat()
    return ""


def parse(payload: dict, api_url: str, company: str = "") -> list[Job]:
    base = api_url.split("/wday/")[0]
    site = api_url.rstrip("/").split("/")[-2]
    out = []
    for it in payload.get("jobPostings", []):
        path = it.get("externalPath", "")
        url = f"{base}/en-US/{site}{path}" if path else ""
        out.append(Job(title=it.get("title", ""), company=company, location=it.get("locationsText", ""),
                       url=url, apply_url=url, posted=posted_from_text(it.get("postedOn", "")),
                       easy_apply="Company website", extra={"workday_api": api_url, "workday_path": path}))
    return out


def search(site: dict, terms: list[str]) -> list[Job]:
    out = []
    for term in terms[:3]:
        with LOCK:
            r = polite_post(site["url"], json={"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": term},
                            headers={"Content-Type": "application/json", "Accept": "application/json"})
        r.raise_for_status()
        out += parse(r.json(), site["url"], site.get("company", ""))
    return out


def fetch_details(job: Job) -> dict:
    api = job.extra.get("workday_api", "")
    path = job.extra.get("workday_path", "")
    if not api or not path:
        return {}
    url = api[: -len("/jobs")] + path if api.endswith("/jobs") else api + path
    with LOCK:
        r = polite_get(url, headers={"Accept": "application/json"})
    r.raise_for_status()
    info = r.json().get("jobPostingInfo", {})
    from bs4 import BeautifulSoup
    return {"description": BeautifulSoup(info.get("jobDescription", ""), "lxml").get_text("\n", strip=True),
            "posted": str(info.get("startDate", ""))[:10], "apply_url": info.get("externalUrl", "")}
