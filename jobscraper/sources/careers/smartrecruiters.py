from __future__ import annotations

from urllib.parse import urlencode

from ...models import Job
from ...net import polite_get

API = "https://api.smartrecruiters.com/v1/companies/{token}/postings"


def parse(payload: dict, company: str = "", token: str = "") -> list[Job]:
    out = []
    for it in payload.get("content", []):
        loc = it.get("location") or {}
        location = ", ".join(x for x in (loc.get("city"), loc.get("region"), loc.get("country")) if x)
        url = f"https://jobs.smartrecruiters.com/{token}/{it.get('id')}" if token else ""
        out.append(Job(title=it.get("name", ""), company=company or (it.get("company") or {}).get("name", ""),
                       location=location, url=url, apply_url=url, posted=str(it.get("releasedDate", ""))[:10],
                       remote=bool(loc.get("remote")), easy_apply="Company website",
                       extra={"sr_ref": it.get("ref", "")}))
    return out


def search(site: dict, terms: list[str]) -> list[Job]:
    out = []
    for term in terms[:3]:
        r = polite_get(f"{API.format(token=site['token'])}?{urlencode({'q': term, 'limit': 100})}")
        r.raise_for_status()
        out += parse(r.json(), site.get("company", ""), site["token"])
    return out


def probe(token: str) -> str | None:
    r = polite_get(API.format(token=token) + "?limit=1", retries=0)
    if r.status_code != 200:
        return None
    data = r.json()
    if not data.get("totalFound"):
        return None
    return ((data.get("content") or [{}])[0].get("company") or {}).get("name") or token
