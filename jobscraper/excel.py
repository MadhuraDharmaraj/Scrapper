"""The Excel workbook (opens in Excel and Google Sheets)."""
from __future__ import annotations

from pathlib import Path
from urllib.parse import quote_plus

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .models import EXCEL_LINK, Job

HEADER_FILL = PatternFill("solid", fgColor="1F3864")
HEADER_FONT = Font(bold=True, color="FFFFFF")
NEW_FILL = PatternFill("solid", fgColor="E2EFDA")
LINK_FONT = Font(color="0563C1", underline="single")

# (header, width, getter). Getter returns a value, or ("link", text, url).
JOB_COLUMNS = [
    ("New", 6, lambda j: "NEW" if not j.emailed else ""),
    ("Tier", 5, lambda j: j.tier),
    ("Category", 18, lambda j: j.category),
    ("Matched role", 24, lambda j: j.role_title),
    ("Job title", 40, lambda j: j.title),
    ("Company", 26, lambda j: j.company),
    ("Target employer", 12, lambda j: "Yes" if j.target_employer else ""),
    ("Location", 26, lambda j: j.location),
    ("Work type", 10, lambda j: j.work_type),
    ("Posted", 11, lambda j: j.posted or (j.first_seen or "")[:10]),
    ("Source", 22, lambda j: ", ".join(j.sources)),
    ("Agency", 8, lambda j: "Agency" if j.recruiter else ""),
    ("Sponsorship (posting)", 14, lambda j: j.sponsorship_posting or "Not read"),
    ("Sponsor register", 22, lambda j: j.employer_register),
    ("UK licence", 24, lambda j: j.licence),
    ("UK people sponsored (CoS)", 12, lambda j: j.cos_count if j.cos_count is not None else ""),
    ("US H-1B approvals", 10, lambda j: j.h1b_count if j.h1b_count is not None else ""),
    ("Experience asked (years)", 10, lambda j: j.experience_years if j.experience_years is not None else ""),
    ("Experience wording", 24, lambda j: j.experience_words),
    ("Qualifications asked", 14, lambda j: j.qualifications),
    ("Apply type", 14, lambda j: j.easy_apply),
    ("Apply link", 12, lambda j: ("link", "Apply", j.best_link)),
    ("Tailor CV", 12, lambda j: ("link", "Tailor CV", j.tailor_link(EXCEL_LINK))),
    ("Apply with Claude", 16, lambda j: ("link", "Apply with Claude", j.assist_apply_link(EXCEL_LINK))),
    ("Sponsorship evidence", 50, lambda j: j.sponsorship_evidence),
]


def _sheet(wb, title, headers_widths):
    ws = wb.create_sheet(title[:31])
    for i, (h, w) in enumerate(headers_widths, 1):
        c = ws.cell(row=1, column=i, value=h)
        c.fill, c.font = HEADER_FILL, HEADER_FONT
        c.alignment = Alignment(wrap_text=True, vertical="center")
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"
    ws.row_dimensions[1].height = 32
    return ws


def _put(ws, row, col, value):
    c = ws.cell(row=row, column=col)
    if isinstance(value, tuple) and value and value[0] == "link":
        _, text, url = value
        if url:
            c.value = text
            c.hyperlink = url
            c.font = LINK_FONT
    else:
        c.value = value
    return c


def _finish(ws, ncols, nrows):
    ws.auto_filter.ref = f"A1:{get_column_letter(ncols)}{max(1, nrows + 1)}"


def write_jobs(wb, title, jobs: list[Job]):
    ws = _sheet(wb, title, [(h, w) for h, w, _ in JOB_COLUMNS])
    for r, j in enumerate(jobs, 2):
        for ci, (_, _, get) in enumerate(JOB_COLUMNS, 1):
            c = _put(ws, r, ci, get(j))
            if not j.emailed:
                if not c.hyperlink:
                    c.fill = NEW_FILL
    _finish(ws, len(JOB_COLUMNS), len(jobs))


def write_rows(wb, title, columns: list[tuple[str, int, str]], rows: list[dict], link_cols=()):
    ws = _sheet(wb, title, [(h, w) for h, w, _ in columns])
    for r, row in enumerate(rows, 2):
        for ci, (h, _, key) in enumerate(columns, 1):
            v = row.get(key, "")
            if key in link_cols:
                v = ("link", "Open", v) if isinstance(v, str) else v
            _put(ws, r, ci, v)
    _finish(ws, len(columns), len(rows))


STARTUP_COLS = [("New", 6, "new_mark"), ("Firm", 24, "firm"), ("Firm type", 14, "type"), ("Focus", 26, "focus"),
                ("HQ", 14, "hq"), ("Job title", 40, "title"), ("Location", 22, "location"),
                ("Posted", 11, "posted"), ("Graduate fit", 18, "graduate_fit"),
                ("Sponsorship (posting)", 14, "sponsorship"), ("Apply link", 10, "link"),
                ("Tailor CV", 12, "tailor"), ("Apply with Claude", 16, "assist")]
HACK_COLS = [("Name", 34, "name"), ("Organiser", 22, "organiser"), ("Focus", 28, "focus"),
             ("Who can enter", 34, "eligibility"), ("Dates", 22, "dates"), ("Deadline", 12, "deadline"),
             ("Days left", 10, "days_left"), ("Format", 16, "format"), ("Prize", 16, "prize"), ("Link", 10, "url")]
SPONSOR_COLS = [("Employer", 30, "employer"), ("Jobs in this file", 10, "jobs"),
                ("Sponsor register", 22, "register"), ("UK licence", 30, "licence"), ("Town", 16, "town"),
                ("UK people sponsored (CoS)", 14, "cos"), ("US H-1B approvals", 12, "h1b"),
                ("All its jobs on LinkedIn", 14, "search")]


def sponsor_rows(jobs: list[Job], sponsors) -> list[dict]:
    by = {}
    for j in jobs:
        r = by.setdefault(j.company, {"employer": j.company, "jobs": 0, "register": j.employer_register,
                                      "licence": j.licence, "town": "", "cos": j.cos_count or "",
                                      "h1b": j.h1b_count or "",
                                      "search": "https://www.linkedin.com/jobs/search/?keywords=" + quote_plus(j.company)})
        r["jobs"] += 1
        if sponsors is not None:
            k = sponsors.lookup("UK", j.company)
            if k:
                r["town"] = sponsors.reg["UK"][k].get("town", "")
    return sorted(by.values(), key=lambda r: (-(r["cos"] or 0), -(r["h1b"] or 0), -r["jobs"], r["employer"]))


def build(path: Path, jobs: list[Job], startups: list[dict], hackathons: list[dict],
          summary_rows: list[tuple], sponsors=None) -> Path:
    wb = Workbook()
    wb.remove(wb.active)
    write_jobs(wb, "Jobs", jobs)
    write_jobs(wb, "Remote Jobs", [j for j in jobs if j.remote])
    write_jobs(wb, "Graduate Schemes", [j for j in jobs if j.is_grad])
    write_jobs(wb, "Internships", [j for j in jobs if j.is_intern])
    write_jobs(wb, "Government Jobs", [j for j in jobs if j.is_gov])
    srows = []
    for s in startups:
        j = s.get("job")
        srows.append({**s, "new_mark": "NEW" if s.get("new") else "",
                      "link": ("link", "Apply", s.get("link", "")),
                      "tailor": ("link", "Tailor CV", j.tailor_link(EXCEL_LINK)) if j else "",
                      "assist": ("link", "Apply with Claude", j.assist_apply_link(EXCEL_LINK)) if j else ""})
    write_rows(wb, "Startups & Boutiques", STARTUP_COLS, srows)
    write_rows(wb, "Hackathons", HACK_COLS, hackathons, link_cols=("url",))
    write_rows(wb, "Sponsor Finder", SPONSOR_COLS, sponsor_rows(jobs, sponsors), link_cols=("search",))
    ws = _sheet(wb, "Run Summary", [("Item", 40), ("Value", 18), ("Detail", 60)])
    for r, row in enumerate(summary_rows, 2):
        for ci, v in enumerate(row, 1):
            ws.cell(row=r, column=ci, value=v)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path
