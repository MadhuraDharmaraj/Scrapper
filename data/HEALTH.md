# Scraper health

Last run: 2026-12-04T20:30:42.768926+00:00

## Needs a look

- linkedin: 5 failures in a row, skipped its remaining searches (HTTPError: 404 Client Error: Not Found for url: https://www.linkedin.com/jobs-guest/jobs/api/seeAllJobPostings/search?keywords=Buy-). Look at jobscraper/sources/linkedin.py
- 1 job descriptions not read within the time budget; they are read next run
- Email failed after retries: Connection unexpectedly closed

## Fixed automatically

- Nothing

## Resting careers sites

- None

## Totals

- raw: 1603
- candidates: 84
- descriptions_read: 83
- stored: 84
- matching: 42
- new: 42
- startups: 0
- hackathons: 1
- minutes: 2.5
- emailed: False

## Jobs found per source, recent runs

| Run | careers | efinancialcareers | google | hackathons | indeed | linkedin | startups |
|---|---|---|---|---|---|---|---|
| 2026-12-04T20:30 | 1267 | 240 | 0 | 1 | 96 | 0 | 0 |
