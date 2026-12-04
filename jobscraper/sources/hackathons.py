"""Competitions and hackathons: hackathons.yaml plus Devpost's public API."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from urllib.parse import urlencode

from .. import state
from ..config import load_yaml
from ..net import polite_get

DEVPOST = "https://devpost.com/api/hackathons"


def _matches(text: str, topics: list[str]) -> bool:
    t = (text or "").lower()
    return any(w.lower() in t for w in topics)


def parse_devpost(payload: dict, topics: list[str]) -> list[dict]:
    rows = []
    for h in payload.get("hackathons", []):
        blob = " ".join([h.get("title", ""), " ".join(t.get("name", "") for t in h.get("themes", []))])
        if not _matches(blob, topics):
            continue
        if h.get("open_state") == "ended":
            continue
        elig = h.get("eligibility_requirement_invite_only_description") or ""
        if re.search(r"students? only|must be (?:a )?(?:current )?student", elig, re.I):
            continue
        rows.append({"name": h.get("title", ""), "organiser": h.get("organization_name", ""),
                     "focus": ", ".join(t.get("name", "") for t in h.get("themes", [])),
                     "eligibility": elig or "See page", "dates": h.get("submission_period_dates", ""),
                     "deadline": "", "days_left": h.get("time_left_to_submission", ""),
                     "format": (h.get("displayed_location") or {}).get("location", ""),
                     "prize": re.sub(r"<[^>]+>", "", h.get("prize_amount", "") or ""), "url": h.get("url", "")})
    return rows


def collect(cfg: dict) -> list[dict]:
    hcfg = cfg.get("hackathons", {}) or {}
    topics = hcfg.get("topic_words", [])
    rows = []
    for e in (load_yaml("hackathons.yaml").get("events") or []):
        dl = e.get("deadline") or ""
        days = ""
        if dl:
            try:
                d = datetime.fromisoformat(str(dl)).date()
                days = (d - datetime.now(timezone.utc).date()).days
                if days < 0:
                    continue
            except ValueError:
                pass
        rows.append({**{k: e.get(k, "") for k in ("name", "organiser", "focus", "eligibility", "format", "prize", "url")},
                     "dates": "", "deadline": dl, "days_left": days})
    if "devpost" in hcfg.get("sources", []):
        for term in ("finance", "investing", "fintech"):
            r = polite_get(f"{DEVPOST}?{urlencode({'search': term, 'status[]': 'open'})}")
            if r.status_code == 200:
                rows += parse_devpost(r.json(), topics)
    seen, out = set(), []
    memo = state.load("hackathons.json", {"first_seen": {}})
    for r in rows:
        if r["name"] in seen:
            continue
        seen.add(r["name"])
        memo["first_seen"].setdefault(r["name"], datetime.now(timezone.utc).isoformat())
        out.append(r)
    state.save("hackathons.json", memo)
    return out
