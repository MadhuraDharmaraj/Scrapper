"""The Job record, its duplicate key and its Claude links."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field, fields
from urllib.parse import quote

COMPANY_DROP = {
    "group", "holdings", "holding", "plc", "ltd", "limited", "inc", "llc", "llp", "corp",
    "corporation", "co", "sa", "ag", "nv", "se", "the", "company", "incorporated", "lp",
}
MAX_LINK = 7500       # email links
EXCEL_LINK = 2000     # Excel and Google Sheets refuse longer hyperlinks


def norm_title(title: str) -> str:
    t = (title or "").lower()
    t = re.sub(r"[^\w\s]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def norm_company(company: str) -> str:
    c = (company or "").lower().replace("&", " and ")
    c = re.sub(r"\band co\b", " ", c)
    words = [w for w in re.split(r"[^a-z0-9]+", c) if w and w not in COMPANY_DROP]
    if words and words[-1] == "and":
        words = words[:-1]
    return "".join(words)


@dataclass
class Job:
    title: str = ""
    company: str = ""
    location: str = ""
    url: str = ""
    apply_url: str = ""
    sources: list = field(default_factory=list)
    posted: str = ""            # ISO date (YYYY-MM-DD) or ""
    description: str = ""
    remote: bool = False
    role_id: str = ""
    role_title: str = ""
    tier: int = 9
    category: str = ""
    is_grad: bool = False
    is_intern: bool = False
    is_gov: bool = False
    target_employer: str = ""
    experience_years: int | None = None
    experience_words: str = ""
    qualifications: str = ""
    sponsorship_posting: str = ""     # Yes / No / Not stated / "" (not read yet)
    sponsorship_evidence: str = ""
    employer_register: str = ""
    licence: str = ""
    cos_count: int | None = None
    h1b_count: int | None = None
    easy_apply: str = ""              # "Easy Apply" / "Company website" / ""
    closed: bool = False
    recruiter: bool = False
    read: bool = False                # description has been fetched/parsed
    first_seen: str = ""
    emailed: bool = False
    excluded: str = ""
    linkedin_id: str = ""
    extra: dict = field(default_factory=dict)  # source-specific data (e.g. workday path)

    @property
    def key(self) -> str:
        return f"{norm_title(self.title)}|{norm_company(self.company)}"

    @property
    def work_type(self) -> str:
        if self.remote:
            return "Remote"
        if re.search(r"\bhybrid\b", f"{self.location} {self.description[:2000]}", re.I):
            return "Hybrid"
        return "On-site"

    @property
    def best_link(self) -> str:
        return self.apply_url or self.url

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Job":
        names = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in names})

    def merge(self, other: "Job") -> None:
        """Merge another sighting of the same job into this one."""
        for s in other.sources:
            if s not in self.sources:
                self.sources.append(s)
        for attr in ("apply_url", "url", "posted", "location", "linkedin_id"):
            if not getattr(self, attr) and getattr(other, attr):
                setattr(self, attr, getattr(other, attr))
        if len(other.description) > len(self.description) and not self.read:
            self.description = other.description
        self.remote = self.remote or other.remote
        for k, v in other.extra.items():
            self.extra.setdefault(k, v)

    # ---- Claude links ----------------------------------------------------------
    def _claude_link(self, command: str, ask: str, max_len: int = MAX_LINK) -> str:
        header = (
            f"{command}\n{ask}\n\nJob title: {self.title}\nCompany: {self.company}\n"
            f"Location: {self.location}\nLink: {self.best_link}\n\nJob description:\n"
        )
        base = "https://claude.ai/new?q="
        link = base + quote(header, safe="")
        desc = re.sub(r"\s+", " ", self.description or "").strip()
        if not desc:
            return link
        # binary search the longest description prefix that fits
        lo, hi = 0, len(desc)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if len(base) + len(quote(header + desc[:mid], safe="")) <= max_len:
                lo = mid
            else:
                hi = mid - 1
        return base + quote(header + desc[:lo], safe="")

    def tailor_link(self, max_len: int = MAX_LINK) -> str:
        return self._claude_link(
            "/cv-tailoring",
            "Tailor my CV honestly to this job ad: one page, ATS-friendly, and give it to me as a PDF.",
            max_len,
        )

    def assist_apply_link(self, max_len: int = MAX_LINK) -> str:
        return self._claude_link(
            "/apply-assistant",
            "Tailor my CV to this job first and give me the PDF. Then, only if I ask, use Claude in "
            "Chrome to fill the application form from my profile. Show drafted answers first and "
            "never press Submit.",
            max_len,
        )
