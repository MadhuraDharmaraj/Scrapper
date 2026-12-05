from openpyxl import load_workbook

from jobscraper import excel, mailer
from jobscraper.models import Job
from jobscraper.sponsor_registers import Sponsors, country_of


def test_excel_smoke(tmp_path):
    jobs = [Job(title="Equity Research Analyst", company="Berenberg", location="London, UK", url="https://x",
                sources=["linkedin"], tier=1, category="Equity Research", role_title="Equity Research Analyst",
                description="desc " * 400, sponsorship_posting="Yes", posted="2026-12-03")]
    p = excel.build(tmp_path / "t.xlsx", jobs, [], [{"name": "CFA Research Challenge", "url": "https://c"}],
                    [("Raw", 1, "")])
    wb = load_workbook(p)
    assert wb.sheetnames[:2] == ["Jobs", "Remote Jobs"]
    ws = wb["Jobs"]
    headers = [c.value for c in ws[1]]
    for h in ("Tailor CV", "Apply with Claude", "Sponsor register", "Experience asked (years)", "Apply link"):
        assert h in headers
    tc = ws.cell(row=2, column=headers.index("Tailor CV") + 1)
    assert tc.value == "Tailor CV" and tc.hyperlink.target.startswith("https://claude.ai/new?q=")
    ac = ws.cell(row=2, column=headers.index("Apply with Claude") + 1)
    assert "apply-assistant" in ac.hyperlink.target
    assert "Sponsor Finder" in wb.sheetnames and "Run Summary" in wb.sheetnames


def test_email_html():
    j = Job(title="Equity Analyst <b>", company="UBS", url="https://x")
    h = mailer.build_html("Subject", [j], [j], [], [], ["warn"], {"linkedin": 3})
    assert "Tailor CV" in h and "Apply with Claude" in h and "&lt;b&gt;" in h


def test_sponsors():
    s = Sponsors({"UK": {"peelhunt": {"name": "Peel Hunt LLP", "rating": ["Worker (A rating)"]}},
                  "US": {"jefferies": {"name": "Jefferies", "approvals": 40}}, "NL": {}})
    uk = Job(title="x", company="Peel Hunt", location="London, England, United Kingdom")
    assert s.passes(uk)
    s.annotate(uk)
    assert uk.employer_register == "Yes (UK register)"
    us_job_at_uk_firm = Job(title="x", company="Peel Hunt", location="New York, NY")
    assert not s.passes(us_job_at_uk_firm)
    nl = Job(title="x", company="Peel Hunt", location="Amsterdam, Netherlands")
    assert s.passes(nl)  # NL register empty -> safety valve
    assert country_of("Boston, MA") == "US" and country_of("Singapore") == ""


def test_email_fits_gmail_clip_limit():
    desc = "Equity research analyst covering European banks, building models and writing notes. " * 80
    jobs = [Job(title=f"Equity Research Analyst {i}", company=f"Bank {i}", url=f"https://x/{i}",
                description=desc, remote=i % 2 == 0, is_intern=i % 3 == 0) for i in range(60)]
    h = mailer.build_html("Subject", jobs[:25], jobs, [], [], ["warn"], {"linkedin": 3})
    assert len(h.encode("utf-8")) <= mailer.GMAIL_CLIP_BYTES
    assert "Tailor CV" in h  # the new-jobs table keeps its Claude links
