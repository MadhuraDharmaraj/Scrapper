from __future__ import annotations

from bs4 import BeautifulSoup

from ...models import Job
from ...net import polite_get

API = "https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true"


def parse(payload: dict, company: str = "") -> list[Job]:
    out = []
    for it in payload.get("jobs", []):
        desc = BeautifulSoup(BeautifulSoup(it.get("content", "") or "", "lxml").get_text(), "lxml").get_text("\n", strip=True)
        out.append(Job(title=it.get("title", ""), company=company,
                       location=(it.get("location") or {}).get("name", ""),
                       url=it.get("absolute_url", ""), apply_url=it.get("absolute_url", ""),
                       posted=str(it.get("updated_at") or it.get("first_published") or "")[:10],
                       description=desc, easy_apply="Company website"))
    return out


def search(site: dict, terms: list[str]) -> list[Job]:
    from . import term_hit
    r = polite_get(API.format(token=site["token"]))
    r.raise_for_status()
    return [j for j in parse(r.json(), site.get("company", "")) if term_hit(j.title, terms)]


def probe(token: str) -> str | None:
    r = polite_get(f"https://boards-api.greenhouse.io/v1/boards/{token}", retries=0)
    return r.json().get("name") if r.status_code == 200 else None
