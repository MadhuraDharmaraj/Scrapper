"""Indeed and Google Jobs through the python-jobspy library."""
from __future__ import annotations

import math

from ..models import Job


def _clean(v):
    if v is None:
        return ""
    if isinstance(v, float) and math.isnan(v):
        return ""
    return v


def search(site: str, terms: list[str], country: str = "UK", hours_old: int = 120,
           results: int = 50, location: str | None = None) -> list[Job]:
    from jobspy import scrape_jobs  # imported lazily: heavy

    if site == "google":
        kw = {"google_search_term": f"{terms[0]} jobs {('in ' + location) if location else ''} since last week".strip()}
        search_term = terms[0]
    else:
        search_term = " OR ".join(f'"{t}"' for t in terms)
        kw = {"country_indeed": country}
    df = scrape_jobs(site_name=[site], search_term=search_term, location=location,
                     results_wanted=results, hours_old=hours_old, description_format="markdown",
                     verbose=0, **kw)
    jobs = []
    if df is None or df.empty:
        return jobs
    for _, r in df.iterrows():
        loc = _clean(r.get("location"))
        posted = _clean(r.get("date_posted"))
        jobs.append(Job(
            title=str(_clean(r.get("title"))), company=str(_clean(r.get("company"))),
            location=str(loc), url=str(_clean(r.get("job_url"))),
            apply_url=str(_clean(r.get("job_url_direct"))),
            posted=str(posted)[:10] if posted else "",
            description=str(_clean(r.get("description"))),
            remote=bool(_clean(r.get("is_remote")) or False), sources=[site],
        ))
    return jobs
