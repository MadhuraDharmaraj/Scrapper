"""LinkedIn public (logged-out) guest job search and job pages."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

from bs4 import BeautifulSoup

from ..models import Job
from ..net import polite_get

SEARCH = "https://www.linkedin.com/jobs-guest/jobs/api/seeAllJobPostings/search"
WORLDWIDE_GEO = "92000000"
JOB = "https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{id}"


def search_url(keywords: str, location: str = "Worldwide", max_age_days: int = 5,
               levels=(1, 2), start: int = 0, remote: bool = False) -> str:
    q = {"keywords": keywords, "f_TPR": f"r{max_age_days * 86400}", "start": start}
    if location and location.lower() != "worldwide":
        q["location"] = location
    else:
        q["geoId"] = WORLDWIDE_GEO
    if levels:
        q["f_E"] = ",".join(str(l) for l in levels)
    if remote:
        q["f_WT"] = "2"
    return f"{SEARCH}?{urlencode(q)}"


def parse_cards(html: str) -> list[Job]:
    soup = BeautifulSoup(html, "lxml")
    jobs = []
    for card in soup.select("div.base-card, div.base-search-card, li > div.job-search-card"):
        t = card.select_one(".base-search-card__title")
        c = card.select_one(".base-search-card__subtitle")
        loc = card.select_one(".job-search-card__location")
        link = card.select_one("a.base-card__full-link, a.base-search-card__full-link") or card.find("a", href=True)
        tm = card.find("time")
        urn = card.get("data-entity-urn", "") or ""
        jid = urn.rsplit(":", 1)[-1] if urn else ""
        url = link["href"].split("?")[0] if link and link.get("href") else ""
        if not jid:
            m = re.search(r"-(\d{6,})(?:\?|/|$)", url)
            jid = m.group(1) if m else ""
        posted = tm.get("datetime", "") if tm else ""
        if not posted and tm:
            posted = relative_date(tm.get_text(" ", strip=True))
        jobs.append(Job(
            title=t.get_text(" ", strip=True) if t else "",
            company=c.get_text(" ", strip=True) if c else "",
            location=loc.get_text(" ", strip=True) if loc else "",
            url=url, posted=posted[:10], sources=["linkedin"], linkedin_id=jid,
        ))
    return [j for j in jobs if j.title]


def relative_date(text: str) -> str:
    m = re.search(r"(\d+)\s+(minute|hour|day|week|month)", text or "")
    if not m:
        return ""
    n, unit = int(m.group(1)), m.group(2)
    days = {"minute": 0, "hour": 0, "day": n, "week": 7 * n, "month": 30 * n}[unit]
    return (datetime.now(timezone.utc) - timedelta(days=days)).date().isoformat()


def search(keywords: str, location: str = "Worldwide", pages: int = 3, max_age_days: int = 5,
           levels=(1, 2), remote: bool = False, tag: str = "linkedin") -> list[Job]:
    out = []
    for p in range(pages):
        r = polite_get(search_url(keywords, location, max_age_days, levels, p * 25, remote))
        if r.status_code in (400, 404) and p:
            break  # past the last page
        if r.status_code == 404 and p == 0:
            # the guest endpoint sometimes answers 404 to a query it dislikes; jobspy's client is the fallback
            return _jobspy_fallback(keywords, location, pages, max_age_days, remote, tag)
        r.raise_for_status()
        cards = parse_cards(r.text)
        for j in cards:
            j.sources = [tag]
            if remote:
                j.remote = True
        out += cards
        if len(cards) < 10:
            break
    return out


def parse_job_page(html: str) -> dict:
    soup = BeautifulSoup(html, "lxml")
    d = soup.select_one(".show-more-less-html__markup, .description__text")
    desc = d.get_text("\n", strip=True) if d else ""
    closed = bool(soup.select_one("figure.closed-job")) or "No longer accepting applications" in html
    apply_url, easy = "", ""
    code = soup.select_one("code#applyUrl")
    if code:
        m = re.search(r"url=([^\"&]+)", code.decode_contents())
        if m:
            from urllib.parse import unquote
            apply_url = unquote(m.group(1))
        easy = "Company website"
    elif soup.select_one("[data-tracking-control-name*='apply-link-offsite'], .apply-button--offsite"):
        easy = "Company website"
    elif soup.select_one("[data-tracking-control-name*='apply-link-onsite'], .apply-button--onsite") or "Easy Apply" in html:
        easy = "Easy Apply"
    crit = {}
    for li in soup.select(".description__job-criteria-item"):
        h = li.select_one(".description__job-criteria-subheader")
        v = li.select_one(".description__job-criteria-text")
        if h and v:
            crit[h.get_text(strip=True)] = v.get_text(strip=True)
    return {"description": desc, "closed": closed, "apply_url": apply_url, "easy_apply": easy,
            "criteria": crit}


def fetch_details(job_id: str) -> dict:
    r = polite_get(JOB.format(id=job_id))
    r.raise_for_status()
    return parse_job_page(r.text)


def _jobspy_fallback(keywords, location, pages, max_age_days, remote, tag):
    from jobspy import scrape_jobs
    loc = None if (not location or location.lower() == "worldwide") else location
    df = scrape_jobs(site_name=["linkedin"], search_term=keywords, location=loc, is_remote=remote,
                     results_wanted=25 * pages, hours_old=max_age_days * 24, verbose=0)
    from .jobspy_src import _clean
    out = []
    if df is None or df.empty:
        return out
    for _, r in df.iterrows():
        url = str(_clean(r.get("job_url")))
        m = re.search(r"/view/(?:[^/]*-)?(\d{6,})", url)
        out.append(Job(title=str(_clean(r.get("title"))), company=str(_clean(r.get("company"))),
                       location=str(_clean(r.get("location"))), url=url,
                       posted=str(_clean(r.get("date_posted")) or "")[:10], sources=[tag],
                       remote=remote, linkedin_id=m.group(1) if m else ""))
    return out
