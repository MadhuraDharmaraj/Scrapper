"""Oracle Recruiting Cloud public requisitions API."""
from __future__ import annotations

from urllib.parse import quote

from ...models import Job
from ...net import polite_get


def parse(payload: dict, host: str, site_number: str, company: str = "") -> list[Job]:
    out = []
    for block in payload.get("items", []):
        for it in block.get("requisitionList", []) or []:
            jid = it.get("Id", "")
            url = f"{host}/hcmUI/CandidateExperience/en/sites/{site_number}/job/{jid}"
            out.append(Job(title=it.get("Title", ""), company=company, location=it.get("PrimaryLocation", ""),
                           url=url, apply_url=url, posted=str(it.get("PostedDate", ""))[:10],
                           description=it.get("ShortDescriptionStr", "") or "", easy_apply="Company website"))
    return out


def search(site: dict, terms: list[str]) -> list[Job]:
    out = []
    for term in terms[:3]:
        finder = f"findReqs;siteNumber={site['site']},keyword=\"{term}\",limit=25,sortBy=POSTING_DATES_DESC"
        url = (f"{site['host']}/hcmRestApi/resources/latest/recruitingCEJobRequisitions"
               f"?onlyData=true&expand=requisitionList&finder={quote(finder, safe=';=,')}")
        r = polite_get(url, headers={"Accept": "application/json"})
        r.raise_for_status()
        out += parse(r.json(), site["host"], site["site"], site.get("company", ""))
    return out
