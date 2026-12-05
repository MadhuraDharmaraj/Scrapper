"""Retries, circuit breakers, outage detection and the health report."""
from __future__ import annotations

import random
import statistics
import threading
import time
import traceback
from datetime import datetime, timedelta, timezone

from . import state

SOURCE_FILES = {
    "linkedin": "jobscraper/sources/linkedin.py",
    "indeed": "jobscraper/sources/jobspy_src.py",
    "google": "jobscraper/sources/jobspy_src.py",
    "efinancialcareers": "jobscraper/sources/efinancialcareers.py",
    "careers": "jobscraper/sources/careers/",
    "government": "jobscraper/sources/government.py",
    "startups": "jobscraper/sources/startups.py",
    "hackathons": "jobscraper/sources/hackathons.py",
    "sponsors": "jobscraper/sponsor_registers.py",
}
BREAK_AFTER = 5
REST_AFTER_RUNS = 3
REST_DAYS = 3
OUTAGE_SHARE = 0.4
LOW_SHARE = 0.2
ZERO_RUNS = 3          # warn when a job source finds nothing this many runs in a row
ZERO_OK = {"startups", "hackathons", "government"}   # side searches where 0 is normal


class CircuitOpen(Exception):
    pass


class Healer:
    def __init__(self, retry_pause=(10, 20)):
        self.lock = threading.Lock()
        self.state = state.load("health.json", {"history": [], "careers_fail": {}, "resting": {}})
        self.retry_pause = retry_pause
        self.consec: dict[str, int] = {}
        self.broken: set[str] = set()
        self.found: dict[str, int] = {}
        self.errors: dict[str, int] = {}
        self.warnings: list[str] = []
        self.fixed: list[str] = []
        self.careers_ok: set[str] = set()
        self.careers_bad: set[str] = set()

    # ---- searches ------------------------------------------------------------
    def run(self, site: str, fn, *args, **kw):
        """Run one search with one retry and a per-site circuit breaker. Returns [] on failure."""
        if site in self.broken:
            raise CircuitOpen(site)
        for attempt in (1, 2):
            try:
                res = fn(*args, **kw) or []
                with self.lock:
                    self.consec[site] = 0
                    if attempt == 2:
                        self.fixed.append(f"{site}: a search failed once and worked on retry")
                return res
            except CircuitOpen:
                raise
            except Exception as e:
                if attempt == 1:
                    time.sleep(random.uniform(*self.retry_pause))
                    continue
                with self.lock:
                    self.errors[site] = self.errors.get(site, 0) + 1
                    self.consec[site] = self.consec.get(site, 0) + 1
                    if self.consec[site] >= BREAK_AFTER and site not in self.broken:
                        self.broken.add(site)
                        self.warnings.append(
                            f"{site}: {BREAK_AFTER} failures in a row, skipped its remaining searches "
                            f"({type(e).__name__}: {str(e)[:120]}). Look at {SOURCE_FILES.get(site.split(':')[0], 'jobscraper/sources')}")
                return []
        return []

    def count(self, source: str, n: int) -> None:
        with self.lock:
            self.found[source] = self.found.get(source, 0) + n

    def side_failure(self, name: str, exc: BaseException) -> None:
        with self.lock:
            self.errors[name] = self.errors.get(name, 0) + 1
            self.warnings.append(f"{name} failed, the email went out without it: "
                                 f"{type(exc).__name__}: {str(exc)[:160]}")
        traceback.print_exception(exc)

    # ---- careers sites ------------------------------------------------------------
    def careers_resting(self, employer: str, now=None) -> bool:
        now = now or datetime.now(timezone.utc)
        until = self.state.get("resting", {}).get(employer)
        if not until:
            return False
        try:
            until_dt = datetime.fromisoformat(until)
        except (TypeError, ValueError):
            until_dt = now  # unreadable date: end the rest rather than crash the run
        if until_dt.tzinfo is None:
            until_dt = until_dt.replace(tzinfo=timezone.utc)
        if until_dt <= now:
            self.state["resting"].pop(employer, None)
            self.fixed.append(f"careers site of {employer} came back from its rest and was retried")
            return False
        return True

    def careers_result(self, employer: str, ok: bool) -> None:
        with self.lock:
            (self.careers_ok if ok else self.careers_bad).add(employer)

    def _finish_careers(self, now) -> None:
        tried = len(self.careers_ok) + len(self.careers_bad)
        fails = self.state.setdefault("careers_fail", {})
        if tried and len(self.careers_bad) / tried > OUTAGE_SHARE and len(self.careers_bad) >= 5:
            self.warnings.append(f"{len(self.careers_bad)} of {tried} careers sites failed in this run: "
                                 "treated as a platform outage, no sites rested")
            return
        for e in self.careers_ok:
            fails.pop(e, None)
        for e in self.careers_bad:
            fails[e] = fails.get(e, 0) + 1
            if fails[e] >= REST_AFTER_RUNS:
                self.state.setdefault("resting", {})[e] = (now + timedelta(days=REST_DAYS)).isoformat()
                fails[e] = 0
                self.fixed.append(f"careers site of {e} failed {REST_AFTER_RUNS} runs in a row: rested for {REST_DAYS} days")

    # ---- end of run -------------------------------------------------------------
    def finish(self, summary: dict) -> None:
        now = datetime.now(timezone.utc)
        self._finish_careers(now)
        hist = self.state.setdefault("history", [])
        for src, n in self.found.items():
            past = [h["found"].get(src) for h in hist[-10:] if src in h.get("found", {})]
            past = [p for p in past if p]
            if len(past) >= 3:
                med = statistics.median(past)
                if med >= 5 and n < LOW_SHARE * med:
                    self.warnings.append(
                        f"{src} found {n} jobs against a usual {med:.0f}: likely blocked or the page layout "
                        f"changed. Look at {SOURCE_FILES.get(src.split(':')[0], 'jobscraper/sources')}")
            # a source that is always 0 never gets a median above, so check zero streaks separately
            recent = [h["found"].get(src) for h in hist[-(ZERO_RUNS - 1):] if src in h.get("found", {})]
            if n == 0 and src not in ZERO_OK and len(recent) == ZERO_RUNS - 1 and not any(recent):
                self.warnings.append(
                    f"{src} found 0 jobs in each of the last {ZERO_RUNS} runs: it is probably broken or blocked. "
                    f"Look at {SOURCE_FILES.get(src.split(':')[0], 'jobscraper/sources')}, or remove it from "
                    "sources in config.yaml")
        hist.append({"time": now.isoformat(), "found": dict(self.found), "errors": dict(self.errors)})
        self.state["history"] = hist[-40:]
        state.save("health.json", self.state)
        last = {"time": now.isoformat(), **summary, "found": self.found, "errors": self.errors,
                "warnings": self.warnings, "fixed": self.fixed, "broken": sorted(self.broken)}
        state.save("last_run.json", last)
        self.write_report(last)

    def write_report(self, last: dict) -> None:
        lines = ["# Scraper health", "", f"Last run: {last['time']}", ""]
        lines += ["## Needs a look", ""] + ([f"- {w}" for w in self.warnings] or ["- Nothing"]) + [""]
        lines += ["## Fixed automatically", ""] + ([f"- {f}" for f in self.fixed] or ["- Nothing"]) + [""]
        resting = self.state.get("resting", {})
        lines += ["## Resting careers sites", ""] + (
            [f"- {k} until {v[:10]}" for k, v in sorted(resting.items())] or ["- None"]) + [""]
        lines += ["## Totals", ""] + [f"- {k}: {v}" for k, v in last.items()
                                      if isinstance(v, (int, float, str)) and k != "time"] + [""]
        hist = self.state.get("history", [])[-8:]
        sources = sorted({s for h in hist for s in h.get("found", {})})
        if hist and sources:
            lines += ["## Jobs found per source, recent runs", "",
                      "| Run | " + " | ".join(sources) + " |",
                      "|---|" + "---|" * len(sources)]
            for h in hist:
                lines.append(f"| {h['time'][:16]} | " + " | ".join(str(h['found'].get(s, '')) for s in sources) + " |")
        state.path("HEALTH.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def health_lines(self) -> list[str]:
        return self.warnings + self.fixed
