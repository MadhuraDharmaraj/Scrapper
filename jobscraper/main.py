"""The pipeline: plan searches, scrape, filter, dedupe, read descriptions, apply rules,
write Excel, email, save state.

    python -m jobscraper.main [--no-email] [--roles ER1-1,ER2-1]
"""
from __future__ import annotations

import argparse
import sys
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from . import excel, mailer, schedule, state
from .config import OUT, config, roles
from .filters import RoleMatcher, apply_filters, parse_date, parse_description, rule_broken
from .healer import CircuitOpen, Healer
from .institutions import Institutions
from .models import Job
from .sources import careers as careers_src
from .sources import efinancialcareers, government, hackathons, jobspy_src, linkedin, startups
from .sources.careers import workday

KEEP_DAYS = 30
RATE_LIMITED = {"linkedin", "careers:workday"}


@dataclass(order=True)
class Search:
    priority: int                      # lower = more important; cut last
    label: str = field(compare=False)
    fn: object = field(compare=False)
    args: tuple = field(default=(), compare=False)
    kwargs: dict = field(default_factory=dict, compare=False)
    source: str = field(default="", compare=False)


def rotate(items: list, per_run: int, slot: int) -> list:
    """A different wrapping slice of the list each slot."""
    if not items or per_run <= 0:
        return []
    if per_run >= len(items):
        return list(items)
    start = (slot * per_run) % len(items)
    return [items[(start + i) % len(items)] for i in range(per_run)]


def selected_roles(only: list[str] | None) -> dict:
    r = roles()
    if not only:
        return r
    return {**r, "roles": [x for x in r.get("roles", []) if x["id"] in only]}


def plan(cfg: dict, roles_cfg: dict, inst: Institutions, slot: int, healer: Healer) -> dict[str, list[Search]]:
    srcs = set(cfg.get("sources", []))
    age = int(cfg.get("max_age_days", 5))
    sites: dict[str, list[Search]] = defaultdict(list)
    role_list = roles_cfg.get("roles", [])
    special = roles_cfg.get("special_roles", {}) or {}

    if "linkedin" in srcs:
        pages = int(cfg.get("linkedin_pages_per_search", 3))
        levels = tuple(cfg.get("linkedin_experience_levels", [1, 2]))
        countries = rotate(cfg.get("linkedin_countries", []), int(cfg.get("linkedin_countries_per_run", 3)), slot)
        for r in role_list:
            for kw in r["keywords"]:
                sites["linkedin"].append(Search(r["tier"] * 10, f"linkedin {kw} worldwide", linkedin.search,
                                                (kw, "Worldwide"), dict(pages=pages, max_age_days=age, levels=levels), "linkedin"))
            for c in countries:
                sites["linkedin"].append(Search(r["tier"] * 10 + 2, f"linkedin {r['title']} {c}", linkedin.search,
                                                (r["title"], c), dict(pages=1, max_age_days=age, levels=levels), "linkedin"))
            sites["linkedin"].append(Search(r["tier"] * 10 + 3, f"linkedin {r['title']} remote", linkedin.search,
                                            (r["title"], "Worldwide"), dict(pages=1, max_age_days=age, levels=levels, remote=True), "linkedin"))
        for kind in ("graduate", "internship"):
            spec = special.get(kind)
            if spec:
                sites["linkedin"].append(Search(15, f"linkedin {spec['title']}", linkedin.search,
                                                (spec["title"], "Worldwide"), dict(pages=2, max_age_days=age, levels=levels), "linkedin"))
        # target employers whose careers site is unknown
        known = state.load("careers_sites.json").get("sites", {})
        unknown = [n for n in inst.names() if n not in known]
        for emp in rotate(unknown, int(cfg.get("linkedin_employers_per_run", 10)), slot):
            sites["linkedin"].append(Search(40, f"linkedin employer {emp}", linkedin.search,
                                            (f"research analyst {emp}", "Worldwide"), dict(pages=1, max_age_days=age, levels=levels), "linkedin"))

    for site in ("indeed", "google"):
        if site not in srcs:
            continue
        countries = rotate(cfg.get("indeed_countries", ["UK"]), int(cfg.get("indeed_countries_per_run", 2)), slot)
        for r in role_list:
            if site == "indeed":
                for c in countries:
                    sites[site].append(Search(r["tier"] * 10, f"indeed {r['title']} {c}", jobspy_src.search,
                                              ("indeed", r["keywords"]), dict(country=c, hours_old=age * 24,
                                              results=int(cfg.get("indeed_results_per_search", 50))), "indeed"))
            else:
                sites[site].append(Search(r["tier"] * 10, f"google {r['title']}", jobspy_src.search,
                                          ("google", [r["title"]]), dict(hours_old=age * 24, results=30), "google"))

    if "efinancialcareers" in srcs:
        for r in role_list:
            for kw in r["keywords"]:
                sites["efinancialcareers"].append(Search(r["tier"] * 10, f"efc {kw}", efinancialcareers.search,
                                                         (kw,), dict(max_age_days=age), "efinancialcareers"))

    if "careers" in srcs:
        discovered = state.load("careers_sites.json").get("sites", {})
        terms = sorted({kw for r in role_list for kw in r["keywords"]}, key=len)[:6] or ["Research Analyst"]
        emps = [n for n in inst.names() if n in discovered]
        for emp in rotate(emps, int(cfg.get("careers_per_run", 60)), slot):
            if healer.careers_resting(emp):
                continue
            site = {**discovered[emp], "company": emp}
            key = f"careers:{site['platform']}"
            sites[key].append(Search(20, f"careers {emp}", _careers_search, (emp, site, terms, healer), {}, "careers"))

    gcfg = cfg.get("government", {}) or {}
    if "government" in srcs or gcfg.get("enabled"):
        for emp in gcfg.get("keywords", []):
            sites["government"].append(Search(30, f"government {emp}", government.search,
                                              (emp, gcfg.get("titles", ["Research Analyst"])), dict(max_age_days=age), "government"))
    return sites


def _careers_search(emp, site, terms, healer):
    try:
        jobs = careers_src.search(emp, site, terms)
        healer.careers_result(emp, True)
        return jobs
    except Exception:
        healer.careers_result(emp, False)
        raise


def run_site(site: str, searches: list[Search], healer: Healer, budget_s: float) -> list[Job]:
    deadline = time.monotonic() + budget_s
    out = []
    ordered = sorted(searches)
    for i, s in enumerate(ordered):
        if time.monotonic() > deadline:
            healer.warnings.append(f"{site}: time budget used, {len(ordered) - i} lower-priority searches cut")
            break
        try:
            jobs = healer.run(site, s.fn, *s.args, **s.kwargs)
        except CircuitOpen:
            break
        healer.count(s.source or site, len(jobs))
        out += jobs
    return out


def scrape(sites: dict[str, list[Search]], healer: Healer, cfg: dict) -> list[Job]:
    budget = float(cfg.get("source_time_budget_minutes", 25)) * 60
    raw: list[Job] = []
    with ThreadPoolExecutor(max_workers=max(1, len(sites))) as ex:
        futs = {ex.submit(run_site, name, ss, healer, budget): name for name, ss in sites.items()}
        for f, name in futs.items():
            try:
                raw += f.result()
            except Exception as e:
                healer.side_failure(name, e)
    return raw


def dedupe(jobs: list[Job]) -> dict[str, Job]:
    out: dict[str, Job] = {}
    for j in jobs:
        k = j.key
        if k in out:
            out[k].merge(j)
        else:
            out[k] = j
    return out


# ---- descriptions ------------------------------------------------------------------
def enrich_one(j: Job) -> None:
    src = j.sources[0] if j.sources else ""
    info = {}
    if len(j.description or "") < 600:
        if j.linkedin_id:
            info = linkedin.fetch_details(j.linkedin_id)
        elif src == "efinancialcareers":
            info = efinancialcareers.fetch_details(j)
        elif src == "careers:workday":
            info = workday.fetch_details(j)
    if info.get("description"):
        j.description = info["description"]
    if info.get("apply_url") and not j.apply_url:
        j.apply_url = info["apply_url"]
    if info.get("easy_apply"):
        j.easy_apply = info["easy_apply"]
    if info.get("posted") and not j.posted:
        j.posted = info["posted"]
    if info.get("closed"):
        j.closed = True
    parse_description(j)
    j.read = True


def enrich_all(queue: list[Job], healer: Healer, cfg: dict) -> int:
    deadline = time.monotonic() + float(cfg.get("description_time_budget_minutes", 20)) * 60
    slow = [j for j in queue if j.linkedin_id or (j.sources and j.sources[0] in RATE_LIMITED)]
    fast = [j for j in queue if j not in slow]
    done = 0
    lock = threading.Lock()

    def work(j):
        nonlocal done
        if time.monotonic() > deadline:
            return
        try:
            enrich_one(j)
            with lock:
                done += 1
        except Exception as e:
            with lock:
                healer.errors["descriptions"] = healer.errors.get("descriptions", 0) + 1
            print(f"Description not read for {j.title!r} at {j.company!r} ({j.best_link}): "
                  f"{type(e).__name__}: {str(e)[:200]}", file=sys.stderr, flush=True)

    # tier 1 first
    slow.sort(key=lambda j: (j.tier, j.posted or ""), reverse=False)
    t = threading.Thread(target=lambda: [work(j) for j in slow])
    t.start()
    with ThreadPoolExecutor(max_workers=6) as ex:
        list(ex.map(work, fast))
    t.join()
    left = sum(1 for j in queue if not j.read)
    if left:
        healer.warnings.append(f"{left} job descriptions not read within the time budget; they are read next run")
    return done


def sort_key(j: Job):
    on_reg = j.employer_register.startswith("Yes")
    return (j.emailed, j.recruiter, j.sponsorship_posting != "Yes", not on_reg, j.tier,
            -(parse_date(j.posted) or parse_date(j.first_seen) or datetime(1970, 1, 1).date()).toordinal())


# ---- main ------------------------------------------------------------------------
def run(send_email: bool = True, only_roles: list[str] | None = None) -> int:
    t0 = time.monotonic()
    now = datetime.now(timezone.utc)
    cfg = config()
    roles_cfg = selected_roles(only_roles)
    matcher = RoleMatcher(roles_cfg, cfg.get("exclude_title_words", []))
    full_matcher = RoleMatcher(roles(), cfg.get("exclude_title_words", []))
    healer = Healer()
    inst = Institutions.load()
    slot = schedule.slot_index(now)

    from . import sponsor_registers
    try:
        sponsor_registers.ensure_loaded()
    except Exception as e:
        healer.side_failure("sponsors", e)
    sponsors = sponsor_registers.Sponsors()
    if not sponsors.any_loaded():
        healer.warnings.append("No sponsor register loaded: sponsorship filter kept every job (safety valve)")

    # side searches in the background
    side: dict[str, list] = {"startups": [], "hackathons": []}

    def side_run(name, fn):
        try:
            side[name] = fn(cfg) if name == "hackathons" else fn(cfg, healer)
            healer.count(name, len(side[name]))
        except Exception as e:
            healer.side_failure(name, e)

    threads = []
    if (cfg.get("startups") or {}).get("enabled", True):
        threads.append(threading.Thread(target=side_run, args=("startups", startups.collect)))
    if (cfg.get("hackathons") or {}).get("enabled", True):
        threads.append(threading.Thread(target=side_run, args=("hackathons", hackathons.collect)))
    for t in threads:
        t.start()

    sites = plan(cfg, roles_cfg, inst, slot, healer)
    print(f"Planned {sum(len(v) for v in sites.values())} searches on {len(sites)} sites", flush=True)
    raw = scrape(sites, healer, cfg)
    drops: dict[str, int] = {}
    cands = dedupe(apply_filters(raw, cfg, matcher, inst, stats=drops))
    print(f"Raw {len(raw)} -> candidates {len(cands)}", flush=True)

    # store
    store = {}
    for rec in state.load("jobs.json").values():
        j = Job.from_dict(rec)
        if j.key in store:
            store[j.key].merge(j)
            store[j.key].emailed = store[j.key].emailed or j.emailed
        else:
            store[j.key] = j
    queue = []
    for k, j in cands.items():
        if k in store:
            s = store[k]
            s.merge(j)
            if not s.read:
                queue.append(s)
        else:
            j.first_seen = now.isoformat()
            store[k] = j
            queue.append(j)
    enriched = enrich_all(queue, healer, cfg)

    # re-check every stored job
    rule_counts: dict[str, int] = {}
    matching = []
    for j in store.values():
        if j.target_employer == "" and inst:
            j.target_employer = inst.match(j.company) or ""
        sponsors.annotate(j)
        if not j.read:
            j.excluded = "unread"
            rule_counts["unread"] = rule_counts.get("unread", 0) + 1
            continue
        j.excluded = rule_broken(j, cfg, full_matcher, sponsors)
        if j.excluded:
            rule_counts[j.excluded] = rule_counts.get(j.excluded, 0) + 1
        else:
            matching.append(j)
    matching.sort(key=sort_key)
    new = [j for j in matching if not j.emailed]
    print(f"Matching {len(matching)}, new {len(new)}", flush=True)

    for t in threads:
        t.join(timeout=max(60, 1800 - (time.monotonic() - t0)))
    startup_memo = state.load("startups.json", {"emailed": []})
    sent_startups = set(startup_memo.get("emailed", []))
    for s in side["startups"]:
        s["new"] = f"{s['firm']}|{s['title']}" not in sent_startups

    stamp = now.astimezone(__import__("zoneinfo").ZoneInfo(cfg.get("email_timezone", "Europe/London")))
    prefix = cfg.get("file_prefix", "er-jobs")
    path = OUT / f"{prefix}-{stamp:%Y-%m-%d-%H%M}.xlsx"
    summary = {"raw": len(raw), "candidates": len(cands), "descriptions_read": enriched,
               "stored": len(store), "matching": len(matching), "new": len(new),
               "startups": len(side["startups"]), "hackathons": len(side["hackathons"]),
               "minutes": round((time.monotonic() - t0) / 60, 1)}
    summary_rows = [("Run time (UTC)", now.isoformat()[:16], "")]
    summary_rows += [(k.replace("_", " ").capitalize(), v, "") for k, v in summary.items()]
    summary_rows += [(f"Found by {k}", v, f"errors: {healer.errors.get(k, 0)}") for k, v in sorted(healer.found.items())]
    summary_rows += [(f"Dropped at quick filter: {k}", v, "") for k, v in sorted(drops.items())]
    summary_rows += [(f"Excluded by rule: {k}", v, "") for k, v in sorted(rule_counts.items())]
    summary_rows += [("Warning", "", w) for w in healer.warnings]
    excel.build(path, matching, side["startups"], side["hackathons"], summary_rows, sponsors)
    print(f"Wrote {path}", flush=True)

    sent = False
    if send_email:
        subject = (f"{cfg.get('email_subject', 'Equity research jobs')}: {len(new)} new, "
                   f"{len(matching)} in last {cfg.get('max_age_days', 5)} days")
        body = mailer.build_html(subject, new, matching, side["startups"], side["hackathons"],
                                 healer.health_lines(), healer.found, int(cfg.get("email_top_new", 25)))
        try:
            mailer.send(subject, body, path)
            sent = True
        except Exception as e:
            healer.warnings.append(f"Email failed after retries: {e}")
            print(f"EMAIL FAILED: {e}", file=sys.stderr)

    if sent:
        for j in new:
            j.emailed = True
        startup_memo = state.load("startups.json", {})
        startup_memo["emailed"] = sorted(sent_startups | {f"{s['firm']}|{s['title']}" for s in side["startups"]})
        state.save("startups.json", startup_memo)
        schedule.write_last_email(now)

    cutoff = now - timedelta(days=KEEP_DAYS)
    kept = {}
    for k, j in store.items():
        fs = j.first_seen or now.isoformat()
        try:
            fsd = datetime.fromisoformat(fs)
        except ValueError:
            fsd = now
        if fsd.tzinfo is None:
            fsd = fsd.replace(tzinfo=timezone.utc)
        if fsd >= cutoff:
            d = j.to_dict()
            d["description"] = (d.get("description") or "")[:6000]
            kept[k] = d
    state.save("jobs.json", kept)
    state.save("descriptions.json", {j.key: j.description[:6000] for j in matching})
    healer.finish({**summary, "emailed": sent, "dropped": drops, "excluded": rule_counts})
    if send_email and not sent:
        return 1
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-email", action="store_true", help="dry run: write the workbook, send nothing")
    ap.add_argument("--roles", default="", help="comma-separated role ids, e.g. ER1-1,ER2-1")
    a = ap.parse_args(argv)
    only = [x.strip() for x in a.roles.split(",") if x.strip()] or None
    return run(send_email=not a.no_email, only_roles=only)


if __name__ == "__main__":
    sys.exit(main())
