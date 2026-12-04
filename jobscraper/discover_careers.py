"""Weekly: find which hiring platform each target employer uses.

    python -m jobscraper.discover_careers
"""
from __future__ import annotations

import re
import sys
import time
from datetime import datetime, timezone

from . import state
from .config import load_yaml
from .institutions import Institutions
from .models import norm_company
from .sources.careers import PLATFORMS, PROBE_ORDER

TIME_LIMIT_S = 110 * 60


def slugs(name: str) -> list[str]:
    base = re.sub(r"[^a-z0-9 ]", "", name.lower().replace("&", "and"))
    words = base.split()
    drop = {"group", "holdings", "plc", "ltd", "limited", "inc", "and", "co", "the", "management",
            "asset", "international", "partners"}
    trimmed = [w for w in words if w not in drop]
    cands = ["".join(words), "-".join(words), "".join(trimmed), "-".join(trimmed)]
    if trimmed:
        cands.append(trimmed[0])
    return [c for c in dict.fromkeys(cands) if len(c) >= 3]


def name_ok(found: str | None, employer: str) -> bool:
    if not found:
        return False
    a, b = norm_company(found), norm_company(employer)
    return bool(a) and bool(b) and (a.startswith(b[:5]) or b.startswith(a[:5]))


def probe(employer: str) -> dict | None:
    for platform in PROBE_ORDER:
        for s in slugs(employer):
            try:
                got = PLATFORMS[platform].probe(s)
            except Exception:
                continue
            if got and (platform in ("lever", "ashby") or name_ok(got, employer)):
                return {"platform": platform, "token": s}
    return None


def main() -> int:
    t0 = time.monotonic()
    inst = Institutions.load()
    manual = load_yaml("careers_sites_manual.yaml") or {}
    manual_sites = manual.get("sites") or {}
    excluded = set(manual.get("exclude") or [])
    hints = load_yaml("careers_candidates.yaml") or {}
    old = state.load("careers_sites.json").get("sites", {})
    sites, missing = {}, []
    for emp in inst.names():
        if emp in manual_sites:
            sites[emp] = manual_sites[emp]
            continue
        if emp in excluded:
            continue
        if emp in hints:
            sites[emp] = hints[emp]
            continue
        if time.monotonic() - t0 > TIME_LIMIT_S:
            if emp in old:
                sites[emp] = old[emp]
            else:
                missing.append(emp)
            continue
        found = probe(emp)
        if found:
            sites[emp] = found
        elif emp in old:
            sites[emp] = old[emp]
        else:
            missing.append(emp)
    state.save("careers_sites.json", {"updated": datetime.now(timezone.utc).isoformat(), "sites": sites})
    state.save("careers_report.json", {"not_found": missing, "found": len(sites)})
    print(f"Careers sites found: {len(sites)}, not found: {len(missing)} (searched on LinkedIn by name instead)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
