"""Role matching, seniority, location, experience, qualifications, recruiter and
sponsorship text checks, and the full rule check."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from .models import Job

SYNONYMS = [
    (r"\bquantitative\b", "quant"),
    (r"\bequities\b", "equity"),
    (r"\bsell[\s-]+side\b", "sellside"),
    (r"\bbuy[\s-]+side\b", "buyside"),
    (r"\bcontroller\b", "control"),
    (r"\bprogram\b", "programme"),
]
GENERIC = {"analyst", "associate", "junior", "graduate", "grad", "intern", "internship",
           "programme", "program", "entry", "level", "trainee", "jr", "the", "of", "and", "in"}
# Single core words that are too loose on their own: they need the whole phrase.
LOOSE = {"equity", "investment", "research", "sector", "industry", "fundamental", "financial",
         "portfolio", "sellside", "buyside"}


def normalise(text: str) -> str:
    t = (text or "").lower()
    t = t.replace("&", " and ")
    for pat, rep in SYNONYMS:
        t = re.sub(pat, rep, t)
    t = re.sub(r"[/\-–—_,.()|:;+]", " ", t)
    t = re.sub(r"[^\w\s]", "", t)
    return re.sub(r"\s+", " ", t).strip()


def words(text: str) -> set[str]:
    return set(normalise(text).split())


def phrase_in(phrase: str, text: str) -> bool:
    p = normalise(phrase)
    return bool(p) and re.search(rf"(?<!\w){re.escape(p)}(?!\w)", normalise(text)) is not None


@dataclass
class Match:
    role_id: str
    role_title: str
    tier: int
    category: str
    is_grad: bool = False
    is_intern: bool = False


class RoleMatcher:
    def __init__(self, roles_cfg: dict, exclude_title_words: list[str] | None = None):
        self.exclude = [normalise(w) for w in (exclude_title_words or [])]
        self.entries = []  # (core set, phrase, role dict)
        for r in roles_cfg.get("roles", []):
            for kw in r.get("keywords", []):
                core = [w for w in normalise(kw).split() if w not in GENERIC]
                self.entries.append((set(core), kw, r))
        self.entries.sort(key=lambda e: -len(e[0]))
        self.special = roles_cfg.get("special_roles", {}) or {}

    def excluded_by_words(self, title: str) -> bool:
        return any(phrase_in(w, title) for w in self.exclude if w)

    def match(self, title: str) -> Match | None:
        if not title or self.excluded_by_words(title):
            return None
        tw = words(title)
        for core, kw, r in self.entries:
            if not core:
                continue
            if len(core) == 1 and next(iter(core)) in LOOSE:
                ok = phrase_in(kw, title)
            else:
                ok = core <= tw
            if ok:
                m = Match(r["id"], r.get("title", kw), int(r.get("tier", 9)), r.get("category", ""))
                m.is_intern = is_internship(title)
                m.is_grad = (not m.is_intern) and bool(re.search(r"\b(graduate|grad)\b", title, re.I))
                return m
        return self.match_special(title)

    def match_special(self, title: str) -> Match | None:
        tw = words(title)
        for kind in ("internship", "graduate"):
            spec = self.special.get(kind)
            if not spec:
                continue
            field_ok = bool(tw & {normalise(w) for w in spec.get("field_words", [])})
            if not field_ok:
                continue
            if any(phrase_in(p, title) for p in spec.get("patterns", [])):
                return Match(spec["id"], spec.get("title", kind), int(spec.get("tier", 1)),
                             spec.get("category", kind), is_grad=kind == "graduate",
                             is_intern=kind == "internship")
        return None


def is_internship(title: str) -> bool:
    return bool(re.search(r"\b(intern|internship|summer analyst|placement|work experience)\b", title or "", re.I))


def is_senior(title: str, senior_words: list[str]) -> bool:
    if not title:
        return False
    t = title.lower()
    for w in senior_words:
        w = w.lower().strip()
        if not w:
            continue
        if w in {"ii", "iii", "iv"}:
            if re.search(rf"(?<![\w]){w}(?![\w])", t):
                return True
            continue
        if re.search(rf"(?<!\w){re.escape(w)}(?!\w)", t):
            return True
    return False


def location_excluded(location: str, excluded: list[str]) -> bool:
    if not location or not excluded:
        return False
    parts = [p.strip().lower() for p in location.split(",") if p.strip()]
    loc = location.lower()
    for e in excluded:
        e = e.strip().lower()
        if not e:
            continue
        if e.endswith("$"):
            if parts and parts[-1] == e[:-1].strip():
                return True
        elif re.search(rf"(?<!\w){re.escape(e)}(?!\w)", loc):
            return True
    return False


# ---- Description parsing --------------------------------------------------------
_NUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
        "nine": 9, "ten": 10}
_YEARS = re.compile(
    r"(?P<n>\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten)\s*(?:\+|plus)?\s*"
    r"(?:(?:-|–|to)\s*\d{1,2}\s*)?\+?\s*years?(?P<after>[^.;\n]{0,80})",
    re.I,
)
_EXP_WORDS = re.compile(r"experience|background|track record|working in|post[- ]qualification", re.I)
_EXP_IGNORE = re.compile(r"years? old|year (?:programme|program|degree|course|scheme|contract|rotation)|"
                         r"internship|university|undergraduate|degree|years? of (?:study|age)", re.I)
_EXP_PHRASES = re.compile(
    r"(proven (?:experience|track record) (?:in|of|with)|demonstrable experience|"
    r"significant experience|extensive experience|substantial experience|"
    r"previous experience (?:in|as|within) (?:a|an)? ?(?:similar|equity|research|buy|sell)|"
    r"prior experience (?:in|as|within) (?:a|an)? ?(?:similar|equity|research|buy|sell)|"
    r"experience (?:as|in) an? (?:equity|research|investment) analyst)",
    re.I,
)


def extract_experience_years(text: str) -> int | None:
    best = None
    for m in _YEARS.finditer(text or ""):
        start = max(0, m.start() - 60)
        window = text[start:m.end()]
        n_raw = m.group("n").lower()
        n = _NUM.get(n_raw) if n_raw in _NUM else int(n_raw)
        if n is None or n > 20:
            continue
        if _EXP_IGNORE.search(text[m.start():m.end() + 10]) or not _EXP_WORDS.search(window):
            continue
        if re.search(r"intern|university|student", window, re.I):
            continue
        best = n if best is None else min(best, n)
    return best


def extract_experience_words(text: str) -> str:
    m = _EXP_PHRASES.search(text or "")
    return m.group(0) if m else ""


QUALIFICATIONS = ["CFA", "ACA", "ACCA", "CIMA", "CAIA", "FRM", "CQF", "IMC", "CPA", "CMT"]
_TRAIN = re.compile(r"(support|sponsor|fund|pay for|study support|help you)[^.]{0,60}"
                    r"(qualification|exam|study|cfa|acca|aca|cima)|(training|study) (?:towards|for) the", re.I)


def extract_qualifications(text: str) -> str:
    found = []
    for q in QUALIFICATIONS:
        for m in re.finditer(rf"\b{q}\b", text or ""):
            ctx = text[max(0, m.start() - 120): m.end() + 120]
            if _TRAIN.search(ctx):
                continue
            if q not in found:
                found.append(q)
            break
    return ", ".join(found)


REFUSE = [
    r"(unable|not able|cannot|can ?not|can't|won't|will not|do not|don't|does not|are not able to)\s+"
    r"(?:\w+\s+){0,3}(?:offer|provide|support)?\s*(?:visa\s+)?sponsor",
    r"no (?:visa )?sponsorship",
    r"sponsorship (?:is )?not (?:available|offered|provided|possible)",
    r"must (?:already )?(?:have|hold|possess) (?:the |a |full |existing )*(?:right|eligibility|authori[sz]ation) to work",
    r"without (?:the need for |requiring )?(?:current or future )?(?:visa )?sponsorship",
    r"not (?:require|need) (?:visa )?sponsorship now or in the future",
    r"(?:only|solely) (?:consider|accept) (?:applications|candidates) (?:from|with) (?:the )?right to work",
]
OFFER = [
    r"visa sponsorship (?:is )?(?:available|offered|provided|possible)",
    r"(?:we|will|can|able to|happy to) (?:\w+ ){0,2}sponsor (?:your |a |the )?(?:visa|work permit|skilled worker|h-?1b)",
    r"sponsorship (?:is )?available",
    r"open to sponsoring",
    r"skilled worker (?:visa )?sponsorship",
]


def classify_sponsorship(text: str) -> tuple[str, str]:
    t = text or ""
    for pat in REFUSE:
        m = re.search(pat, t, re.I)
        if m:
            return "No", _sentence(t, m.start())
    for pat in OFFER:
        m = re.search(pat, t, re.I)
        if m:
            return "Yes", _sentence(t, m.start())
    return "Not stated", ""


def _sentence(text: str, pos: int) -> str:
    start = max(text.rfind(".", 0, pos), text.rfind("\n", 0, pos)) + 1
    end_candidates = [i for i in (text.find(".", pos), text.find("\n", pos)) if i != -1]
    end = min(end_candidates) + 1 if end_candidates else len(text)
    return re.sub(r"\s+", " ", text[start:end]).strip()[:300]


CLOSED = re.compile(r"no longer accepting applications|this job is no longer available|"
                    r"position has been filled|applications? (?:are|is) (?:now )?closed", re.I)


def is_closed(text: str) -> bool:
    return bool(CLOSED.search(text or ""))


KNOWN_AGENCIES = {"hays", "michael page", "robert walters", "robert half", "harvey nash", "reed",
                  "randstad", "adecco", "page executive", "selby jennings", "oxford knight",
                  "venturi", "hunter bond", "morgan mckinley", "korn ferry", "goodman masson",
                  "jefferson frank", "eFinancialCareers".lower(), "dartmouth partners",
                  "walker hamill", "anson mccade", "investigo", "barclay simpson"}
RECRUITER_WORDS = re.compile(r"\b(recruitment|recruiting|staffing|resourcing|talent|search|"
                             r"headhunt\w*|consultants?|executive search|personnel)\b", re.I)


def is_recruiter(company: str) -> bool:
    c = (company or "").lower()
    return any(a in c for a in KNOWN_AGENCIES) or bool(RECRUITER_WORDS.search(c))


# ---- Pass 1 ----------------------------------------------------------------
def parse_date(s) -> date | None:
    if not s:
        return None
    if isinstance(s, datetime):
        return s.date()
    if isinstance(s, date):
        return s
    try:
        return datetime.fromisoformat(str(s)[:10]).date()
    except ValueError:
        return None


DATE_FILTERED_SOURCES = {"linkedin", "careers", "indeed", "google", "efinancialcareers"}


def apply_filters(raw: list[Job], cfg: dict, matcher: RoleMatcher, institutions=None,
                  today: date | None = None, stats: dict | None = None) -> list[Job]:
    today = today or datetime.now(timezone.utc).date()
    max_age = int(cfg.get("max_age_days", 5))
    stats = stats if stats is not None else {}
    out = []

    def drop(reason):
        stats[reason] = stats.get(reason, 0) + 1

    for j in raw:
        if not j.title or not (j.url or j.apply_url):
            drop("no_title_or_url")
            continue
        d = parse_date(j.posted)
        src_family = (j.sources[0].split(":")[0] if j.sources else "")
        if d is None and src_family not in DATE_FILTERED_SOURCES:
            drop("no_date")
            continue
        if d and (today - d).days > max_age:
            drop("age")
            continue
        m = matcher.match(j.title)
        if not m:
            drop("role")
            continue
        if is_senior(j.title, cfg.get("senior_title_words", [])):
            drop("senior")
            continue
        if location_excluded(j.location, cfg.get("excluded_locations", [])):
            drop("location")
            continue
        j.role_id, j.role_title, j.tier, j.category = m.role_id, m.role_title, m.tier, m.category
        j.is_grad, j.is_intern = j.is_grad or m.is_grad, j.is_intern or m.is_intern
        if re.search(r"\bremote\b", j.location or "", re.I):
            j.remote = True
        j.recruiter = is_recruiter(j.company)
        if institutions is not None:
            j.target_employer = institutions.match(j.company) or ""
        out.append(j)
    return out


# ---- Description enrichment fields --------------------------------------------------
def parse_description(j: Job) -> None:
    text = j.description or ""
    j.experience_years = extract_experience_years(text)
    j.experience_words = extract_experience_words(text)
    j.qualifications = extract_qualifications(text)
    j.sponsorship_posting, j.sponsorship_evidence = classify_sponsorship(text)
    j.closed = j.closed or is_closed(text)


# ---- Pass 2 ----------------------------------------------------------------
RULE_ORDER = ["role", "senior", "location", "years", "experience_words", "qualification",
              "refuses_sponsorship", "sponsorship", "closed", "age"]


def rule_broken(j: Job, cfg: dict, matcher: RoleMatcher, sponsors=None,
                today: date | None = None) -> str:
    today = today or datetime.now(timezone.utc).date()
    m = matcher.match(j.title)
    if not m:
        return "role"
    if is_senior(j.title, cfg.get("senior_title_words", [])):
        return "senior"
    if location_excluded(j.location, cfg.get("excluded_locations", [])):
        return "location"
    max_years = cfg.get("max_years_experience")
    if max_years is not None and j.experience_years is not None and j.experience_years > int(max_years):
        return "years"
    if cfg.get("experience_filter", "any") == "any" and j.experience_words and not (j.is_grad or j.is_intern):
        return "experience_words"
    if cfg.get("exclude_professional_qualifications") and j.qualifications:
        return "qualification"
    if j.sponsorship_posting == "No":
        return "refuses_sponsorship"
    mode = cfg.get("sponsorship_filter", "posting_or_employer")
    if mode != "lenient":
        offers = j.sponsorship_posting == "Yes"
        if mode == "posting_only":
            if not offers:
                return "sponsorship"
        else:
            if not offers and sponsors is not None and not sponsors.passes(j):
                return "sponsorship"
    if j.closed:
        return "closed"
    d = parse_date(j.posted) or parse_date(j.first_seen)
    if d and (today - d).days > int(cfg.get("max_age_days", 5)):
        return "age"
    return ""
