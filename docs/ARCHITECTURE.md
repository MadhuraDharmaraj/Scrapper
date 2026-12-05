# Equity Research Job Scraper: Architecture

This is the architecture of the job scraper in `EQR.zip`, set up for **equity research analyst**
roles so it can be rebuilt on another device. Everything here comes from the zip
(`ARCHITECTURE.md`, `BUILD_GUIDE.md`, `architecture.svg`, `equity_research_analyst_keywords.md`,
`500_equity_research_companies.md`). Where this document adds something the zip does not
contain, it is marked **[Suggestion]**.

> The zip contains the design documents and the inputs (keywords, companies), not the Python
> source code. The paste-ready prompt (`CLAUDE_CODE_PROMPT.md`) therefore asks Claude Code to
> write the code from this specification.

---

## 1. In one paragraph

A scheduled GitHub Actions workflow wakes up 75 minutes before each of four daily email times
(00:00, 06:00, 12:00, 18:00 Europe/London). It searches LinkedIn, Indeed, Google Jobs,
eFinancialCareers and the careers sites of target employers for equity research roles. It drops
anything too senior, too old, in an excluded country, asking for too much experience or
qualifications, or with no route to visa sponsorship. It merges the same job found on several
sites into one row, compares the result with a saved store to mark which jobs are new, and emails
an Excel workbook of every matching job from the last few days with the new ones first. Side
searches add startups and boutique firms, competitions, and public-sector jobs. Every job carries
"Tailor CV" and "Apply with Claude" links. The run commits its state (`data/`) back to the
repository, which is how the next run remembers what it already sent. **There is no server and
no database: GitHub Actions is the computer and the git repository is the storage.**

## 2. Diagram

![Architecture diagram](architecture.svg)

Text version:

```
 ┌──────────── 1. WHEN IT RUNS (scrape.yml) ─────────────┐
 │ Hourly cron (backup) │ Timer chain (main) │ Manual run │
 └───────────────┬──────────────────────────────────────┘
                 ▼
      Is an email due?  (schedule.py due)  ── no ──▶ stop
                 │ yes
                 ▼
 ┌──────────── 2. SCRAPE (sites in parallel, time-budgeted) ───────────┐
 │ LinkedIn guest │ Indeed/Google (jobspy) │ eFinancialCareers │        │
 │ Careers sites (Workday, Oracle, Greenhouse, Lever, Ashby, SmartRec.) │
 │ Public sector │ side threads: startups & boutiques, competitions    │
 └───────────────┬─────────────────────────────────────────────────────┘
                 ▼ raw results
   ① Quick filters + merge duplicates (key = norm. title | norm. company)
                 ▼ candidates
   ② Compare with data/jobs.json (30-day memory)
                 ▼ new / unread
   ③ Read descriptions → experience, qualifications, sponsorship, apply link, closed
                 ▼
   ④ Re-check EVERY stored job against all rules ◀── sponsor registers (UK/US/NL)
                 ▼ matching jobs, NEW first
 ┌──────────── 4. DELIVER ───────────────────────────────────────────┐
 │ Excel workbook │ Email via Gmail SMTP │ commit data/ back to repo │
 └───────────────────────────────────────────────────────────────────┘
   Self-healing (healer.py) wraps the whole run.
   WEEKLY (discover.yml): find careers sites + download sponsor registers.
```

## 3. Design principles

- **Configuration, not code.** Roles, keywords, employers, countries, exclusions, seniority
  words, experience limits, sponsorship rules and email times live in YAML/CSV.
- **Serverless, stateless compute.** Each run starts on a fresh machine; all memory is in `data/`,
  committed to git.
- **Polite, public access only.** Public pages and public APIs, random 1.5–3.5 s pauses, rotating
  user agents, backoff on 429/5xx. No logins or paid APIs.
- **Fail soft.** One failing search, site or side feature never stops the email.
- **Rules re-applied to everything.** Each run re-checks every stored job against current rules.
- **Human in the loop.** The system finds, ranks and prepares; a person reviews and presses Submit.

## 4. Repository layout

| Path | What it is |
|---|---|
| `.github/workflows/scrape.yml` | Main workflow: due check, scrape, email, commit state, timer for the next run |
| `.github/workflows/discover.yml` | Weekly: find employers' careers sites, download sponsor registers |
| `jobscraper/main.py` | Pipeline: plan, scrape, filter, dedupe, read descriptions, apply rules, Excel, email |
| `jobscraper/schedule.py` | `due` (is an email due?) and `wait` (sleep until the next run start) |
| `jobscraper/sources/*.py` | One module per source (linkedin, jobspy, efinancialcareers, careers platforms, government, startups, hackathons) |
| `jobscraper/filters.py` | Role matching, seniority, location, experience, qualifications, recruiter and sponsorship text checks |
| `jobscraper/sponsor_registers.py` | Downloads and looks up visa-sponsor registers and sponsorship figures |
| `jobscraper/discover_careers.py` | Finds which hiring platform each target employer uses |
| `jobscraper/institutions.py` | Loads `institutions.csv`, matches employer names to it |
| `jobscraper/models.py` | `Job` record, its duplicate key and its Claude links |
| `jobscraper/healer.py` | Retries, circuit breakers, outage detection, health report |
| `jobscraper/excel.py`, `jobscraper/mailer.py` | Workbook and email |
| `jobscraper/http.py` | Shared HTTP session with pauses and backoff |
| `config.yaml`, `roles.yaml`, `institutions.csv`, `startups.yaml`, `hackathons.yaml` | Tunable configuration |
| `careers_candidates.yaml`, `careers_sites_manual.yaml` | Hints and overrides for careers-site discovery |
| `apply_profile.example.yaml` | Fields an application profile needs (real answers stay private) |
| `data/` | State committed back after each run |
| `tests/` | Unit tests |

## 5. When it runs

```yaml
email_times: ["00:00", "06:00", "12:00", "18:00"]
email_timezone: Europe/London
run_lead_minutes: 75
```

Three triggers, all passing through one gate:

1. **Timer chain (main).** After each run a `timer` job runs `python -m jobscraper.schedule wait`,
   sleeps until the next run start, then dispatches the workflow with `chained=true`. A concurrency
   group with cancel-in-progress keeps only one timer. Jobs are capped at 6 h, so on long gaps the
   timer starts a run that finds nothing due and waits again.
2. **Hourly cron (backup).** If the chain breaks, the next hourly run sees a missed slot and sends it.
3. **Manual "Run workflow".** Always runs; unticking "Send the email" is a dry run that only uploads
   the Excel artifact.

**Gate:** `schedule.py due` prints `true` when `data/last_email_utc` is older than the most recent
run start. Scheduled/chained runs stop in seconds when it says `false`. The job does `git pull`
first. Scrape and weekly workflows share one concurrency group so they never race on `data/`.

## 6. Data sources

`plan()` builds the run's searches grouped by site. Searches within a site run sequentially, sites
run in parallel, each site has `source_time_budget_minutes`; the least important searches are cut
first. `rotate(items, per_run, slot)` takes a different slice of long lists (countries, employers)
each run.

| Source | How it is read | What is searched |
|---|---|---|
| LinkedIn | Public logged-out guest search, BeautifulSoup | Every role worldwide + rotating countries; experience levels; age limit; a few pages; remote-only search; target employers by name when their careers site can't be read |
| Indeed | `python-jobspy` | Every role in rotating countries, keywords OR'd |
| Google Jobs | `python-jobspy` (switchable; off since Dec 2026, returned 0 jobs) | One search per role title |
| eFinancialCareers | The site's own JSON search API, HTML fallback | Each role's keywords. This sector board fits equity research well |
| Employer careers sites | Public job APIs: Workday, Oracle, Greenhouse, Lever, Ashby, SmartRecruiters | Every target employer whose platform was discovered weekly |
| Public sector | NHS Jobs feed; civil-service departments on LinkedIn | Keywords in `config.yaml` → `government` |

**Side searches** (background threads, own sheets): startups & boutiques (`startups.yaml`, public
ATS boards, early-career filter) and competitions & hackathons (registry, Devpost API,
`hackathons.yaml`).

## 7. Equity research configuration

### 7.1 Roles (`roles.yaml`) from `equity_research_analyst_keywords.md`

| id | tier | category | title | keywords |
|---|---|---|---|---|
| ER1-1 | 1 | Equity Research | Equity Research Analyst | Equity Research Analyst, Equity Research Associate, Research Associate Equities, Sell-Side Equity Research, Buy-Side Equity Research |
| ER1-2 | 1 | Equity Research | Equity Analyst | Equity Analyst, Sell-Side Analyst, Buy-Side Analyst, Fundamental Equity Analyst, Fundamental Analyst |
| ER1-3 | 1 | Equity Research | Sector Analyst | Sector Analyst, Industry Analyst |
| ER2-1 | 2 | Investment Research | Investment Research Analyst | Investment Research Analyst, Investment Analyst, Portfolio Research Analyst |
| ER2-2 | 2 | Investment Research | Financial Research Analyst | Financial Research Analyst |
| GRAD | special | Graduate schemes | Graduate Equity Research | Graduate Equity Research Analyst, Graduate Programme, Analyst Program |
| INTERN | special | Internships | Equity Research Intern | Equity Research Intern |

**Role matching:** each keyword is lowercased, symbols normalised, synonyms mapped, and generic
words removed (analyst, associate, junior, graduate, intern, programme). A title matches when it
contains **all** core words of a keyword, most specific first. **Field-specific note:** after
removing "analyst", several ER keywords collapse to one loose word (`equity`, `investment`,
`sector`, `industry`, `fundamental`, `research`). Those must be in the *loose-word* list in
`filters.py` so they only match as the whole phrase (e.g. "Industry Analyst"), otherwise
"Equity Derivatives Trader" or "Investment Banking Analyst" would match.

**[Suggestion]** add `exclude_title_words` for neighbouring roles that share words:
`investment banking`, `private equity`, `equity capital markets`, `ECM`, `derivatives`,
`trader`, `sales`, `credit`, `fixed income`, `real estate`.

### 7.2 Target employers (`institutions.csv`) from `500_equity_research_companies.md`

The 500 companies (200 US, 171 Europe, 129 Asia-Pacific/EM) are converted to
`config/institutions.csv` with columns `Institution,Sector,Ticker,Exchange,Region`. The original
pipeline only needs `Institution,Sector`; the extra columns are ignored by it.

Important caveat: the source file describes these as a **coverage universe** (companies to
analyse). Only 81 are Financials; most of the rest (Apple, Nike, Tesla…) rarely hire equity
research analysts. They still work as careers-site targets for investment analyst, strategy and
IR roles, but **[Suggestion]** add the employers that actually hire ER analysts as a second list,
`config/er_employers_suggested.csv` (investment banks, brokers, independent research houses,
asset managers and research outsourcing firms). Both are loaded by `institutions.py`; the
`Sector` column `Research employer` gives them priority in rotation.

### 7.3 Rules (`config.yaml`)

| Setting | Value from the zip | ER note |
|---|---|---|
| `max_age_days` | 5 | keep |
| `sponsorship_filter` | `posting_or_employer` | keep (UK/US/NL registers) |
| `sources` | `[linkedin, efinancialcareers, indeed, careers, government]` | **[Suggestion]** drop `government` or retarget it (Bank of England, FCA, HM Treasury, ONS) — NHS jobs are not relevant to ER |
| `senior_title_words` | senior, lead, head, director, manager, principal, VP, II, III… | add `vice president`, `executive director`, `md` **[Suggestion]** |
| `max_years_experience` | configurable | **[Suggestion]** 2 for an early-career search |
| `exclude_professional_qualifications` | true | **[Suggestion]** set `false` or whitelist "CFA candidate / Level I", because most ER ads mention CFA as *preferred*, which would otherwise drop them |
| `excluded_locations` | configurable, `$` suffix = last part only | set to your preference |

## 8. Filtering

**Pass 1, quick filters (`apply_filters`)** — drop when: no title/URL; no date (unless the source
already filters by date) or older than `max_age_days`; title doesn't match a role; title too
senior; location excluded. Survivors are tagged with role, tier, category, remote, graduate
scheme, internship, public sector, target-employer name.

**Pass 2, full rule check (`rule_broken`)** — first failed rule, in order: role match → not
senior → location allowed → years ≤ `max_years_experience` → no experience asked in words (if
`experience_filter: any`) → no professional qualification asked (if enabled) → posting does not
refuse sponsorship → sponsorship rule passes → not closed → within `max_age_days`.

## 9. Duplicates and memory

`Job.key = normalised title | normalised company` (company with group/holdings/plc/ltd/inc removed,
squashed). Same key → one row, all sources listed, first apply link/description/date kept.

`data/jobs.json` holds every job seen in 30 days with `emailed` and `excluded`. Each run: load and
re-key → keep already-read records, queue new/unread for description reading → read → re-check
every stored job → **new** = passes all rules and `emailed` false → after a successful send set
`emailed: true`, write `data/last_email_utc`, prune >30 days, commit. Dry runs mark nothing.

## 10. Reading descriptions and sponsorship

`enrich_all` fetches full text when the summary is short (LinkedIn job page, eFinancialCareers,
Workday API), rate-limited sites one at a time within `description_time_budget_minutes`. It
extracts: smallest "N years" near experience words; professional qualifications (unless training
offered); sponsorship Yes / No / Not stated with the evidence sentence (refusal wins); Easy Apply
vs company site and the employer URL; closed postings.

**Three sponsorship layers:** (1) the posting's own words; (2) government registers downloaded
weekly into `data/sponsor_registers.json` — UK Home Office licensed sponsors, US USCIS H-1B
employer data, NL IND recognised sponsors — names cleaned identically and matched by prefix,
last week's list kept on failure; (3) published figures only: UK certificates of sponsorship from
the Home Office FOI workbook in `data/foi/`, US H-1B approvals. Safety valve: if a register is
missing, the job is kept.

Modes: `posting_or_employer` (default), `posting_only`, `lenient`.

## 11. Output

**Order:** new first → direct employers before recruiters → posting offers sponsorship → employer
on the register → tier 1 before tier 2 → newest.

**Workbook sheets:** Jobs · Remote Jobs · Graduate Schemes · Internships · Government Jobs ·
Startups & Boutiques · Hackathons · Sponsor Finder · Run Summary. Kept as a 7-day Actions artifact.

**Email:** subject with new count and total; HTML table of top new jobs with Apply / Tailor CV /
Apply with Claude links; sections per sheet; "Run health"; per-source counts; workbook attached.
Gmail SMTP over SSL (`SMTP_HOST`/`SMTP_PORT` override).

## 12. Claude links

`Job.tailor_link()` and `Job.assist_apply_link()` open `claude.ai/new?q=…` with a request
pre-typed (job details + as much of the ad as fits). **Tailor CV** calls the `cv-tailoring`
skill; **Apply with Claude** calls `apply-assistant`, which tailors the CV, fills the form with
Claude in Chrome from a private profile only when asked, and never presses Submit.

## 13. Self-healing (`healer.py`)

| Problem | Response |
|---|---|
| Search fails | Retry once after a pause |
| Site fails 5× in one run | Skip its remaining searches |
| Careers site fails 3 runs in a row | Rest 3 days, then retry |
| Many careers sites fail at once | Treat as platform outage |
| Source finds <20% of its usual count | Flag likely block/layout change |
| Email fails | 3 retries with backoff; nothing marked emailed; run fails |
| Side feature fails | Email goes out without it |
| Run fails before email | `last_email_utc` unchanged → hourly backup retries |

Writes `data/last_run.json`, `data/health.json`, `data/HEALTH.md`. Every push does
`git pull --rebase` first.

## 14. Weekly maintenance (`discover.yml`, Sunday 02:30 UTC)

1. `discover_careers.py`: per employer, try `careers_candidates.yaml` Workday/Oracle hints; guess
   board slugs and probe Greenhouse/Lever/Ashby/SmartRecruiters; web-search for Workday/Oracle
   URLs. `careers_sites_manual.yaml` always wins. Output `data/careers_sites.json` and
   `data/careers_report.json` (not found → searched on LinkedIn by name).
2. Download sponsor registers. 3. Commit both.

## 15. State in `data/`

`jobs.json` · `descriptions.json` · `last_email_utc` · `last_run.json` · `health.json`,
`HEALTH.md` · `careers_sites.json`, `careers_report.json` · `sponsor_registers.json`,
`sponsor_details.json`, `uk_cos.json`, `foi/` · `startups.json` · `hackathons.json`

## 16. Secrets

GitHub → Settings → Secrets and variables → Actions: `GMAIL_USER`, `GMAIL_APP_PASSWORD`,
`MAIL_TO` (optional). Built-in `GITHUB_TOKEN` with `contents: write` and `actions: write`.
The repository must be **public** for unlimited free Actions minutes, so no personal data in it.

## 17. What changes for equity research (checklist)

1. `roles.yaml` → section 7.1.
2. `institutions.csv` → the 500 companies, plus the suggested ER employers.
3. `startups.yaml` → **[Suggestion]** boutique research and investment firms; `role_areas`:
   equity research, investment research, investment analysis.
4. `config.yaml` → section 7.3.
5. Keep eFinancialCareers; retarget or switch off `government`; hackathon topic words →
   **[Suggestion]** stock pitch, investment challenge, CFA Research Challenge, equity research
   competition.
6. Code strings: loose-word and synonym lists in `filters.py`, graduate/intern patterns, hackathon
   topic words, email subject "Equity research job digest", file prefix `er-jobs`.
