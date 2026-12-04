from __future__ import annotations

from ...models import Job
from ...net import polite_get

API = "https://api.ashbyhq.com/posting-api/job-board/{token}?includeCompensation=false"


def parse(payload: dict, company: str = "") -> list[Job]:
    out = []
    for it in payload.get("jobs", []):
        out.append(Job(title=it.get("title", ""), company=company, location=it.get("location", ""),
                       url=it.get("jobUrl", ""), apply_url=it.get("applyUrl", ""),
                       posted=str(it.get("publishedAt", ""))[:10],
                       description=it.get("descriptionPlain", ""), remote=bool(it.get("isRemote")),
                       easy_apply="Company website"))
    return out


def search(site: dict, terms: list[str]) -> list[Job]:
    from . import term_hit
    r = polite_get(API.format(token=site["token"]))
    r.raise_for_status()
    return [j for j in parse(r.json(), site.get("company", "")) if term_hit(j.title, terms)]


def probe(token: str) -> str | None:
    r = polite_get(API.format(token=token), retries=0)
    return token if r.status_code == 200 and "jobs" in r.json() else None
