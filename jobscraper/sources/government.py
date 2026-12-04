"""Public-sector jobs: regulator and department names searched on LinkedIn (off by default for ER)."""
from __future__ import annotations

from ..models import Job
from . import linkedin


def search(employer: str, titles: list[str], max_age_days: int = 5) -> list[Job]:
    out = []
    for t in titles:
        jobs = linkedin.search(f"{t} {employer}", "United Kingdom", pages=1,
                               max_age_days=max_age_days, levels=(), tag="government")
        for j in jobs:
            j.is_gov = True
        out += jobs
    return out
