from __future__ import annotations

from datetime import datetime, timezone

from ...models import Job
from ...net import polite_get

API = "https://api.lever.co/v0/postings/{token}?mode=json"


def parse(items: list, company: str = "") -> list[Job]:
    out = []
    for it in items:
        ts = it.get("createdAt")
        posted = datetime.fromtimestamp(ts / 1000, timezone.utc).date().isoformat() if ts else ""
        cats = it.get("categories") or {}
        out.append(Job(title=it.get("text", ""), company=company, location=cats.get("location", ""),
                       url=it.get("hostedUrl", ""), apply_url=it.get("applyUrl", ""), posted=posted,
                       description=it.get("descriptionPlain", "") + "\n" + it.get("additionalPlain", ""),
                       remote=(it.get("workplaceType") == "remote"), easy_apply="Company website"))
    return out


def search(site: dict, terms: list[str]) -> list[Job]:
    from . import term_hit
    r = polite_get(API.format(token=site["token"]))
    r.raise_for_status()
    return [j for j in parse(r.json(), site.get("company", "")) if term_hit(j.title, terms)]


def probe(token: str) -> str | None:
    r = polite_get(API.format(token=token), retries=0)
    return token if r.status_code == 200 and isinstance(r.json(), list) else None
