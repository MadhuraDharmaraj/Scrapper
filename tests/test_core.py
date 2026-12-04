from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from jobscraper import filters, schedule
from jobscraper.config import load_yaml
from jobscraper.filters import RoleMatcher, rule_broken
from jobscraper.main import dedupe, rotate, sort_key
from jobscraper.models import EXCEL_LINK, MAX_LINK, Job, norm_company
from jobscraper.sources import linkedin

FIX = Path(__file__).parent / "fixtures"
ROLES = load_yaml("roles.yaml")
CFG = load_yaml("config.yaml")
M = RoleMatcher(ROLES, CFG["exclude_title_words"])


@pytest.mark.parametrize("title,role", [
    ("Equity Research Analyst", "ER1-1"),
    ("Graduate Equity Research Associate - Consumer", "ER1-1"),
    ("Equities Research Associate", "ER1-1"),
    ("Sell-Side Analyst, TMT", "ER1-2"),
    ("Industry Analyst – Semiconductors", "ER1-3"),
    ("Investment Analyst", "ER2-1"),
    ("Junior Financial Research Analyst", "ER2-2"),
    ("Equity Research Summer Internship 2027", "ER1-1"),
])
def test_role_match(title, role):
    m = M.match(title)
    assert m and m.role_id == role


@pytest.mark.parametrize("title", [
    "Equity Derivatives Trader", "Investment Banking Analyst", "Private Equity Analyst",
    "Equity Capital Markets Analyst", "Research Scientist", "Software Engineer",
    "Equity Sales Analyst", "Industry Manager",
])
def test_role_no_match(title):
    assert M.match(title) is None


def test_special_roles():
    m = M.match("Investment Research Graduate Programme 2027")
    assert m is not None
    i = M.match("Summer Analyst - Equity Research")
    assert i and i.is_intern


@pytest.mark.parametrize("title,senior", [
    ("Senior Equity Analyst", True), ("Equity Research Analyst II", True), ("VP, Equity Research", True),
    ("Head of Research", True), ("Equity Research Associate", False), ("Investment Analyst (Industrials)", False),
])
def test_senior(title, senior):
    assert filters.is_senior(title, CFG["senior_title_words"]) is senior


def test_location_dollar_rule():
    assert filters.location_excluded("Tbilisi, Georgia", ["Georgia$"])
    assert not filters.location_excluded("Atlanta, Georgia, United States", ["Georgia$"])
    assert filters.location_excluded("Moscow, Russia", ["Russia"])


@pytest.mark.parametrize("text,years", [
    ("You will have 3+ years of experience in equity research.", 3),
    ("Minimum two years' experience in a buy-side role", 2),
    ("1-2 years of relevant experience", 1),
    ("A 2 year programme for graduates", None),
    ("Candidates must be 18 years old", None),
    ("No experience required.", None),
])
def test_experience(text, years):
    assert filters.extract_experience_years(text) == years


@pytest.mark.parametrize("text,cls", [
    ("Visa sponsorship is available.", "Yes"),
    ("We are unable to sponsor visas for this role.", "No"),
    ("Applicants must already have the right to work in the UK. Visa sponsorship available.", "No"),
    ("A great opportunity.", "Not stated"),
])
def test_sponsorship(text, cls):
    assert filters.classify_sponsorship(text)[0] == cls


def test_qualifications():
    assert filters.extract_qualifications("CFA charterholder required") == "CFA"
    assert filters.extract_qualifications("We will support your CFA studies") == ""


def test_job_key():
    a = Job(title="Equity Research Analyst!", company="Goldman Sachs Group, Inc.")
    b = Job(title="equity research analyst", company="Goldman Sachs")
    assert a.key == b.key
    assert norm_company("Berenberg & Co.") == norm_company("Berenberg")


def test_dedupe_merges_sources():
    a = Job(title="Equity Analyst", company="UBS", url="u1", sources=["linkedin"])
    b = Job(title="Equity Analyst", company="UBS AG", url="u2", apply_url="a2", sources=["indeed"])
    out = dedupe([a, b])
    assert len(out) == 1
    j = next(iter(out.values()))
    assert j.sources == ["linkedin", "indeed"] and j.apply_url == "a2"


def test_claude_links_fit():
    j = Job(title="Equity Research Analyst", company="Jefferies", location="London", url="https://x",
            description="word " * 5000)
    t = j.tailor_link()
    assert t.startswith("https://claude.ai/new?q=%2Fcv-tailoring") and len(t) <= MAX_LINK
    assert j.assist_apply_link(EXCEL_LINK).startswith("https://claude.ai/new?q=%2Fapply-assistant")
    assert len(j.assist_apply_link(EXCEL_LINK)) <= EXCEL_LINK


def test_rotate():
    items = list(range(10))
    assert rotate(items, 3, 0) == [0, 1, 2]
    assert rotate(items, 3, 4) == [2, 3, 4]
    assert rotate(items, 20, 1) == items
    seen = set()
    for s in range(4):
        seen |= set(rotate(items, 3, s))
    assert seen == set(items)


def test_schedule_due():
    cfg = {"email_times": ["00:00", "06:00", "12:00", "18:00"], "email_timezone": "Europe/London",
           "run_lead_minutes": 75}
    now = datetime(2026, 12, 4, 17, 0, tzinfo=timezone.utc)  # slot for 18:00 started 16:45
    assert schedule.latest_slot_start(now, cfg) == datetime(2026, 12, 4, 16, 45, tzinfo=timezone.utc)
    assert schedule.is_due(now, datetime(2026, 12, 4, 12, 5, tzinfo=timezone.utc), cfg)
    assert not schedule.is_due(now, datetime(2026, 12, 4, 16, 50, tzinfo=timezone.utc), cfg)
    assert schedule.next_slot_start(now, cfg) == datetime(2026, 12, 4, 22, 45, tzinfo=timezone.utc)
    summer = datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc)  # BST: 18:00 local = 17:00 UTC
    assert schedule.next_slot_start(summer, cfg) == datetime(2026, 7, 1, 15, 45, tzinfo=timezone.utc)


class FakeSponsors:
    def __init__(self, ok):
        self.ok = ok

    def passes(self, j):
        return self.ok


def _job(**kw):
    d = dict(title="Equity Research Analyst", company="Peel Hunt", location="London, UK", url="u",
             posted="2026-12-03", read=True, sponsorship_posting="Not stated")
    d.update(kw)
    return Job(**d)


def test_rule_order():
    today = date(2026, 12, 4)
    sp = FakeSponsors(True)
    assert rule_broken(_job(), CFG, M, sp, today) == ""
    assert rule_broken(_job(title="Chef"), CFG, M, sp, today) == "role"
    assert rule_broken(_job(title="Senior Equity Analyst"), CFG, M, sp, today) == "senior"
    assert rule_broken(_job(experience_years=5), CFG, M, sp, today) == "years"
    assert rule_broken(_job(experience_words="proven experience in"), CFG, M, sp, today) == "experience_words"
    assert rule_broken(_job(sponsorship_posting="No", experience_years=5), CFG, M, sp, today) == "years"
    assert rule_broken(_job(sponsorship_posting="No"), CFG, M, sp, today) == "refuses_sponsorship"
    assert rule_broken(_job(), CFG, M, FakeSponsors(False), today) == "sponsorship"
    assert rule_broken(_job(sponsorship_posting="Yes"), CFG, M, FakeSponsors(False), today) == ""
    assert rule_broken(_job(closed=True), CFG, M, sp, today) == "closed"
    assert rule_broken(_job(posted="2026-11-01"), CFG, M, sp, today) == "age"
    assert filters.RULE_ORDER[0] == "role" and filters.RULE_ORDER[-1] == "age"


def test_sort_new_first():
    a = _job(emailed=True, tier=1)
    b = _job(title="Equity Analyst", tier=2)
    c = _job(title="Sector Analyst", tier=1, recruiter=True)
    assert sorted([a, c, b], key=sort_key) == [b, c, a]


def test_linkedin_parse():
    jobs = linkedin.parse_cards((FIX / "linkedin_search.html").read_text())
    assert len(jobs) == 2
    assert jobs[0].title == "Equity Research Analyst" and jobs[0].company == "Berenberg"
    assert jobs[0].linkedin_id == "4012345678" and jobs[0].posted == "2026-12-03"
    assert "?" not in jobs[0].url
    d = linkedin.parse_job_page((FIX / "linkedin_job.html").read_text())
    assert "Visa sponsorship" in d["description"]
    assert d["apply_url"] == "https://careers.example.com/job/1"


def test_apply_filters():
    cfg = {**CFG}
    today = date(2026, 12, 4)
    raw = linkedin.parse_cards((FIX / "linkedin_search.html").read_text())
    kept = filters.apply_filters(raw, cfg, M, today=today)
    assert [j.title for j in kept] == ["Equity Research Analyst"]
