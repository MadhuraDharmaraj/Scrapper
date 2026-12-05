# Equity research job scraper

Finds entry-level **equity research and investment research** jobs every 6 hours and emails an
Excel workbook (opens in Excel or Google Sheets) with the new ones first. Every job has an
**Apply** link, a **Tailor CV** link and an **Apply with Claude** link.

It runs entirely on GitHub Actions. There is no server and no database: the `data/` folder in this
repository is the scraper's memory, committed back after each run. The full design is in
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## When the email arrives

00:00, 06:00, 12:00 and 18:00 London time (`email_times` in `config.yaml`). Each run starts 75
minutes earlier. A self-chaining timer job starts each run; an hourly scheduled run is the backup.

## Where it looks

LinkedIn (public guest search), Indeed (python-jobspy; Google Jobs is supported but off in `config.yaml` because it returned nothing), eFinancialCareers, and the
careers sites (Workday, Oracle, Greenhouse, Lever, Ashby, SmartRecruiters) of the employers in
`er_employers_suggested.csv` and `institutions.csv`. Side searches: boutique firms in
`startups.yaml` and competitions in `hackathons.yaml` / Devpost.

## Setup (once)

1. Gmail account that sends the digest: turn on 2-Step Verification, then create an app password.
2. **Settings → Secrets and variables → Actions**, add `GMAIL_USER`, `GMAIL_APP_PASSWORD` and
   `MAIL_TO` (where the digest goes; defaults to `GMAIL_USER`).
3. **Settings → Actions → General → Workflow permissions**: Read and write permissions.
4. **Actions → Find careers sites → Run workflow** (up to 2 hours; then weekly on Sundays).
5. **Actions → Equity research job digest → Run workflow** with "Send the email" unticked for a
   dry run (download the `er-jobs-excel` artifact), then ticked for a real email. From then on it
   runs by itself.
6. For the Claude links: create Claude skills named exactly `cv-tailoring` and `apply-assistant`
   (fields in `apply_profile.example.yaml`), and install Claude in Chrome. Keep real answers in
   the private skill, never in this public repository.

Optional: put the Home Office FOI workbook of certificates of sponsorship per sponsor in
`data/foi/` to fill the "UK people sponsored" column.

## Configure

| File | What it controls |
|---|---|
| `roles.yaml` | Roles, tiers and job-title keywords |
| `config.yaml` | Sources, age limit, countries, seniority words, excluded titles and locations, experience and qualification rules, sponsorship mode, email times |
| `er_employers_suggested.csv`, `institutions.csv` | Target employers |
| `startups.yaml`, `hackathons.yaml` | Boutique firms and competitions |
| `careers_sites_manual.yaml` | Careers sites to add or exclude by hand |

## Run locally

```bash
pip install -r requirements.txt
python -m pytest
python -m jobscraper.main --no-email --roles ER1-1   # writes out/*.xlsx, sends nothing
python -m jobscraper.schedule due                    # is an email due now?
```

## Health

Each run writes `data/HEALTH.md` (what needs a look, what was fixed automatically, resting careers
sites, jobs per source over recent runs) and `data/last_run.json`.
