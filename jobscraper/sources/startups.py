"""Startups and boutique firms from startups.yaml, read from their public ATS boards."""
from __future__ import annotations

import re

from .. import state
from ..config import load_yaml
from ..filters import classify_sponsorship, extract_experience_years, is_senior, normalise, phrase_in
from ..models import Job
from .careers import PLATFORMS, PROBE_ORDER

GRAD_WORDS = re.compile(r"\b(graduate|junior|entry|associate|analyst|intern|trainee|new grad|early career)\b", re.I)


def slugs(name: str) -> list[str]:
    base = re.sub(r"[^a-z0-9 ]", "", name.lower().replace("&", "and"))
    words = base.split()
    cands = ["".join(words), "-".join(words)]
    trimmed = [w for w in words if w not in {"group", "capital", "partners", "and", "co", "research", "limited", "ltd"}]
    if trimmed:
        cands += ["".join(trimmed), "-".join(trimmed)]
    return list(dict.fromkeys(c for c in cands if c))


def find_board(name: str) -> str:
    for platform in PROBE_ORDER:
        for s in slugs(name):
            try:
                if PLATFORMS[platform].probe(s):
                    return f"{platform}:{s}"
            except Exception:
                continue
    return ""


def collect(cfg: dict, healer=None) -> list[dict]:
    scfg = cfg.get("startups", {}) or {}
    firms = (load_yaml("startups.yaml").get("firms") or [])
    memo = state.load("startups.json", {"boards": {}, "first_seen": {}})
    lookups = int(scfg.get("lookups_per_run", 5))
    areas = scfg.get("role_areas", [])
    excl = scfg.get("exclude_title_words", [])
    senior = cfg.get("senior_title_words", [])
    rows = []
    for f in firms:
        name = f.get("name", "")
        board = f.get("board") or memo["boards"].get(name, "")
        if not board and lookups > 0:
            lookups -= 1
            board = find_board(name) or "none"
            memo["boards"][name] = board
        if not board or board == "none" or ":" not in board:
            continue
        platform, token = board.split(":", 1)
        try:
            jobs = PLATFORMS[platform].search({"token": token, "company": name}, areas)
        except Exception as e:
            if healer:
                healer.count("startups_errors", 1)
            continue
        for j in jobs:
            title = j.title
            if not any(phrase_in(a, title) or set(normalise(a).split()) <= set(normalise(title).split()) for a in areas):
                continue
            if any(phrase_in(w, title) for w in excl) or is_senior(title, senior):
                continue
            spons, _ = classify_sponsorship(j.description)
            if spons == "No":
                continue
            yrs = extract_experience_years(j.description)
            grad_fit = ("Graduate-friendly" if GRAD_WORDS.search(title) or re.search(r"graduate|recent grad", j.description, re.I)
                        else "No experience asked" if yrs is None else "")
            if not grad_fit or (yrs is not None and yrs > int(cfg.get("max_years_experience", 2))):
                continue
            key = f"{name}|{title}"
            first = memo["first_seen"].setdefault(key, state_now())
            rows.append({"firm": name, "type": f.get("stage", ""), "focus": f.get("focus", ""),
                         "hq": f.get("hq", ""), "title": title, "location": j.location,
                         "posted": j.posted, "graduate_fit": grad_fit, "sponsorship": spons,
                         "link": j.apply_url or j.url, "first_seen": first, "new": False,
                         "job": j})
    state.save("startups.json", memo)
    return rows


def state_now() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()
