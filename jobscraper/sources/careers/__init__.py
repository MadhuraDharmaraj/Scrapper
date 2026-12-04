"""Employer careers sites through each hiring platform's public job API.

A site record (from data/careers_sites.json or careers_sites_manual.yaml) looks like
{"platform": "greenhouse", "token": "acme"} or
{"platform": "workday", "url": "https://acme.wd1.myworkdayjobs.com/wday/cxs/acme/Careers/jobs"} or
{"platform": "oracle", "host": "https://xxx.fa.em2.oraclecloud.com", "site": "CX_1"}.
"""
from __future__ import annotations

from ...models import Job
from . import ashby, greenhouse, lever, oracle, smartrecruiters, workday

PLATFORMS = {
    "workday": workday, "oracle": oracle, "greenhouse": greenhouse, "lever": lever,
    "ashby": ashby, "smartrecruiters": smartrecruiters,
}
PROBE_ORDER = ["greenhouse", "lever", "ashby", "smartrecruiters"]


def search(employer: str, site: dict, terms: list[str]) -> list[Job]:
    mod = PLATFORMS[site["platform"]]
    jobs = mod.search(site, terms)
    for j in jobs:
        j.company = j.company or employer
        j.sources = [f"careers:{site['platform']}"]
        j.target_employer = employer
    return jobs


def term_hit(title: str, terms: list[str]) -> bool:
    """Cheap pre-filter for boards that return every job: any core word of any term in the title."""
    t = (title or "").lower()
    keys = {"research", "equity", "equities", "analyst", "investment"}
    return any(k in t for k in keys)
