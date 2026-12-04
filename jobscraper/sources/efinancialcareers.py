"""eFinancialCareers: the JSON search API its website calls, with an HTML fallback.

The endpoint is not documented. If the HEALTH report flags this source, open the public search
page in a browser, look at the network request it makes for results and update API/params here.
"""
from __future__ import annotations

import json
import re
from urllib.parse import quote, urlencode

from bs4 import BeautifulSoup

from ..models import Job
from ..net import polite_get

API = "https://job-search-api.efinancialcareers.com/v1/efc/jobs/search"
SITE = "https://www.efinancialcareers.com"
HTML_SEARCH = "https://www.efinancialcareers.com/jobs/{slug}"
DETAIL_API = "https://job-search-api.efinancialcareers.com/v1/efc/jobs/{id}"


def _first(d: dict, *keys, default=""):
    for k in keys:
        cur = d
        for part in k.split("."):
            cur = cur.get(part) if isinstance(cur, dict) else None
            if cur is None:
                break
        if cur not in (None, ""):
            return cur
    return default


def parse_api(payload: dict) -> list[Job]:
    items = payload.get("data") or payload.get("jobs") or payload.get("results") or []
    jobs = []
    for it in items:
        if not isinstance(it, dict):
            continue
        url = _first(it, "detailsPageUrl", "jobUrl", "url", "applyUrl")
        if url and url.startswith("/"):
            url = SITE + url
        loc = _first(it, "jobLocation.displayName", "location.displayName", "jobLocation.city",
                     "location", "city")
        if isinstance(loc, dict):
            loc = ", ".join(str(v) for v in loc.values() if isinstance(v, str))
        jobs.append(Job(
            title=str(_first(it, "title", "jobTitle")), company=str(_first(it, "companyName", "company.name", "company")),
            location=str(loc), url=url, posted=str(_first(it, "postedDate", "datePosted", "postedAt"))[:10],
            description=BeautifulSoup(str(_first(it, "description", "summary")), "lxml").get_text(" ", strip=True),
            remote=bool(re.search(r"remote", str(_first(it, "workArrangementType", "workplaceType")), re.I)),
            sources=["efinancialcareers"], extra={"efc_id": str(_first(it, "id", "jobId"))},
        ))
    return [j for j in jobs if j.title]


def parse_html(html: str) -> list[Job]:
    soup = BeautifulSoup(html, "lxml")
    jobs = []
    # 1) embedded JSON-LD
    for s in soup.select('script[type="application/ld+json"]'):
        try:
            data = json.loads(s.string or "")
        except (TypeError, json.JSONDecodeError):
            continue
        items = data.get("itemListElement", []) if isinstance(data, dict) else []
        for it in items:
            it = it.get("item", it) if isinstance(it, dict) else {}
            if it.get("@type") == "JobPosting":
                org = it.get("hiringOrganization") or {}
                loc = it.get("jobLocation") or {}
                if isinstance(loc, list):
                    loc = loc[0] if loc else {}
                addr = loc.get("address", {}) if isinstance(loc, dict) else {}
                jobs.append(Job(title=it.get("title", ""), company=org.get("name", ""),
                                location=", ".join(x for x in (addr.get("addressLocality"), addr.get("addressCountry")) if isinstance(x, str) and x),
                                url=it.get("url", ""), posted=str(it.get("datePosted", ""))[:10],
                                description=BeautifulSoup(it.get("description", ""), "lxml").get_text(" ", strip=True),
                                sources=["efinancialcareers"]))
    if jobs:
        return jobs
    # 2) result cards
    for card in soup.select("efc-job-card, div.job-card, li.job-card, article"):
        a = card.find("a", href=re.compile(r"/jobs-"))
        if not a:
            continue
        title = a.get_text(" ", strip=True)
        comp = card.select_one(".company, [data-gtm*='company'], .job-card-company")
        loc = card.select_one(".location, .job-card-location")
        href = a["href"]
        jobs.append(Job(title=title, company=comp.get_text(" ", strip=True) if comp else "",
                        location=loc.get_text(" ", strip=True) if loc else "",
                        url=href if href.startswith("http") else SITE + href,
                        sources=["efinancialcareers"]))
    return jobs


def search(keyword: str, max_age_days: int = 5, pages: int = 2) -> list[Job]:
    out: list[Job] = []
    api_failed = False
    posted = "PAST_WEEK" if max_age_days > 3 else "PAST_3_DAYS"
    for page in range(1, pages + 1):
        params = {"q": keyword, "page": page, "pageSize": 50, "filters.postedDate": posted,
                  "language": "en", "includeRemote": "true"}
        try:
            r = polite_get(f"{API}?{urlencode(params)}", headers={"Accept": "application/json"})
            if r.status_code != 200:
                api_failed = True
                break
            jobs = parse_api(r.json())
        except ValueError:
            api_failed = True
            break
        out += jobs
        if len(jobs) < 50:
            break
    if api_failed and not out:
        slug = quote(keyword.lower().replace(" ", "-"))
        r = polite_get(HTML_SEARCH.format(slug=slug))
        r.raise_for_status()
        out = parse_html(r.text)
    return out


def fetch_details(job: Job) -> dict:
    eid = job.extra.get("efc_id")
    if eid:
        try:
            r = polite_get(DETAIL_API.format(id=eid), headers={"Accept": "application/json"})
            if r.status_code == 200:
                d = r.json().get("data", r.json())
                desc = BeautifulSoup(str(_first(d, "description", "jobDescription")), "lxml").get_text("\n", strip=True)
                if desc:
                    return {"description": desc, "apply_url": _first(d, "applyUrl", "externalApplyUrl")}
        except ValueError:
            pass
    r = polite_get(job.url)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "lxml")
    for s in soup.select('script[type="application/ld+json"]'):
        try:
            data = json.loads(s.string or "")
        except (TypeError, json.JSONDecodeError):
            continue
        if isinstance(data, dict) and data.get("@type") == "JobPosting":
            return {"description": BeautifulSoup(data.get("description", ""), "lxml").get_text("\n", strip=True)}
    body = soup.select_one(".job-description, [class*='description']")
    return {"description": body.get_text("\n", strip=True) if body else ""}
