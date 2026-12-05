"""Government visa-sponsor registers (UK, US H-1B, NL) and published sponsorship figures.

    python -m jobscraper.sponsor_registers   -> download and save data/sponsor_registers.json
"""
from __future__ import annotations

import csv
import io
import re
import sys
from datetime import datetime, timezone

from bs4 import BeautifulSoup

from . import state
from .config import DATA, config
from .net import polite_get
from .models import Job, norm_company

UK_PAGE_API = "https://www.gov.uk/api/content/government/publications/register-of-licensed-sponsors-workers"
UK_MIRRORS = ["https://uktiersponsors.co.uk/sponsors.csv"]  # public mirror, used if GOV.UK fails
US_H1B_URLS = [
    "https://www.uscis.gov/sites/default/files/document/data/h1b_datahubexport-{year}.csv",
    "https://www.uscis.gov/sites/default/files/document/data/Employer%20Information%20{year}.csv",
]
NL_URL = "https://ind.nl/en/public-register-recognised-sponsors/public-register-labour-and-highly-skilled-migrants"

COUNTRY_WORDS = {
    "UK": ["united kingdom", "uk", "england", "scotland", "wales", "northern ireland", "london",
           "manchester", "edinburgh", "glasgow", "birmingham", "leeds", "bristol", "cambridge",
           "oxford", "belfast", "cardiff", "reading", "gb", "great britain"],
    "US": ["united states", "usa", "us", "new york", "ny", "boston", "chicago", "san francisco",
           "los angeles", "california", "texas", "ma", "ca", "il", "nj", "ct", "greenwich",
           "stamford", "charlotte", "miami", "seattle", "washington", "dc", "atlanta", "dallas",
           "houston", "denver", "philadelphia", "minneapolis", "baltimore"],
    "NL": ["netherlands", "amsterdam", "rotterdam", "the hague", "utrecht", "eindhoven", "holland"],
}


def country_of(location: str) -> str:
    loc = (location or "").lower()
    parts = [p.strip() for p in re.split(r"[,/|]", loc) if p.strip()]
    for country, ws in COUNTRY_WORDS.items():
        for w in ws:
            if len(w) <= 3:
                if any(p == w for p in parts):
                    return country
            elif re.search(rf"(?<!\w){re.escape(w)}(?!\w)", loc):
                return country
    return ""


def clean(name: str) -> str:
    return norm_company(name)


# ---- downloads ---------------------------------------------------------------
def _uk() -> dict:
    csv_url = None
    try:
        meta = polite_get(UK_PAGE_API).json()
        for doc in meta.get("details", {}).get("attachments", []) or []:
            u = doc.get("url", "")
            if u.lower().endswith(".csv"):
                csv_url = u
                break
    except Exception:
        csv_url = None
    urls = ([csv_url] if csv_url else []) + UK_MIRRORS
    for u in urls:
        try:
            r = polite_get(u, timeout=120)
            if r.status_code != 200 or len(r.content) < 10000:
                continue
            text = r.content.decode("utf-8-sig", errors="replace")
            out = {}
            for row in csv.DictReader(io.StringIO(text)):
                name = row.get("Organisation Name") or row.get("Organisation name") or ""
                k = clean(name)
                if not k:
                    continue
                rec = out.setdefault(k, {"name": name.strip(), "town": (row.get("Town/City") or "").strip(),
                                          "rating": set(), "routes": set()})
                if row.get("Type & Rating"):
                    rec["rating"].add(row["Type & Rating"].strip())
                if row.get("Route"):
                    rec["routes"].add(row["Route"].strip())
            if len(out) > 1000:
                return {k: {**v, "rating": sorted(v["rating"]), "routes": sorted(v["routes"])}
                        for k, v in out.items()}
        except Exception:
            continue
    raise RuntimeError("UK register download failed")


def _us() -> dict:
    year = datetime.now(timezone.utc).year
    out: dict[str, dict] = {}
    for y in range(year, year - 4, -1):
        for pattern in US_H1B_URLS:
            try:
                r = polite_get(pattern.format(year=y), timeout=120)
            except Exception:
                continue
            if r.status_code != 200 or len(r.content) < 10000:
                continue
            text = r.content.decode("utf-8-sig", errors="replace")
            sample = text[:4000]
            delim = "\t" if sample.count("\t") > sample.count(",") else ","
            for row in csv.DictReader(io.StringIO(text), delimiter=delim):
                row = {(k or "").strip().lower(): v for k, v in row.items()}
                name = row.get("employer") or row.get("employer (petitioner) name") or ""
                k = clean(name)
                if not k:
                    continue
                approvals = 0
                for col, v in row.items():
                    if "approval" in col:
                        try:
                            approvals += int(str(v).replace(",", "") or 0)
                        except ValueError:
                            pass
                rec = out.setdefault(k, {"name": name.strip(), "approvals": 0, "year": y})
                if rec["year"] == y:
                    rec["approvals"] += approvals
            if out:
                return out
    raise RuntimeError("US H-1B data download failed")


def _nl() -> dict:
    r = polite_get(NL_URL, timeout=60)
    soup = BeautifulSoup(r.text, "lxml")
    out = {}
    for td in soup.select("table tr td:first-child"):
        name = td.get_text(" ", strip=True)
        k = clean(name)
        if k:
            out[k] = {"name": name}
    if len(out) < 100:
        raise RuntimeError("NL register looked empty")
    return out


def download() -> dict:
    old = state.load("sponsor_registers.json")
    result = {"updated": datetime.now(timezone.utc).isoformat(), "errors": {}}
    for country, fn in (("UK", _uk), ("US", _us), ("NL", _nl)):
        try:
            result[country] = fn()
            print(f"{country}: {len(result[country])} sponsors")
        except Exception as e:  # keep last week's list
            result["errors"][country] = str(e)[:200]
            if old.get(country):
                result[country] = old[country]
            print(f"{country}: failed ({e}); kept previous ({len(old.get(country, {}))})")
    if all(result.get(c) == old.get(c) for c in ("UK", "US", "NL")) and result["errors"] == old.get("errors", {}):
        # same registers as last week: leave the 26 MB file alone so git doesn't commit it again
        print("Sponsor registers unchanged; file not rewritten")
        return old
    state.save("sponsor_registers.json", result)
    return result


# ---- lookups -----------------------------------------------------------------
class Sponsors:
    def __init__(self, data: dict | None = None):
        data = data if data is not None else state.load("sponsor_registers.json")
        self.reg = {c: data.get(c) or {} for c in ("UK", "US", "NL")}
        self.cos = state.load("uk_cos.json")  # clean name -> certificates per year (from FOI workbook)
        self._cache: dict[tuple[str, str], str | None] = {}

    def loaded(self, country: str) -> bool:
        return bool(self.reg.get(country))

    def any_loaded(self) -> bool:
        return any(self.reg.values())

    def lookup(self, country: str, company: str) -> str | None:
        """Return the register key for this company in that country, or None."""
        ck = (country, company)
        if ck in self._cache:
            return self._cache[ck]
        k = clean(company)
        reg = self.reg.get(country) or {}
        hit = None
        if k and k in reg:
            hit = k
        elif k and len(k) >= 5:
            for rk in reg:
                if rk.startswith(k) or (len(rk) >= 6 and k.startswith(rk)):
                    hit = rk
                    break
        self._cache[ck] = hit
        return hit

    def status(self, j: Job) -> tuple[str, list[str]]:
        country = country_of(j.location)
        hits = [c for c in ("UK", "US", "NL") if self.lookup(c, j.company)]
        if country and country in hits:
            return f"Yes ({country} register)", hits
        if hits:
            return "Sponsors in " + ", ".join(hits), hits
        return "", hits

    def annotate(self, j: Job) -> None:
        j.employer_register, hits = self.status(j)
        uk = self.lookup("UK", j.company)
        if uk:
            rec = self.reg["UK"][uk]
            j.licence = "; ".join(rec.get("rating", []))[:120]
            if uk in self.cos:
                j.cos_count = self.cos[uk]
        us = self.lookup("US", j.company)
        if us:
            j.h1b_count = self.reg["US"][us].get("approvals")

    def passes(self, j: Job) -> bool:
        """posting_or_employer rule for a job whose posting doesn't offer sponsorship."""
        if not self.any_loaded():
            return True  # safety valve
        country = country_of(j.location)
        if country:
            if not self.loaded(country):
                return True  # safety valve
            return bool(self.lookup(country, j.company))
        if j.remote and not j.location:
            return True
        return any(self.lookup(c, j.company) for c in ("UK", "US", "NL"))


def load_foi() -> None:
    """Read the Home Office FOI workbook in data/foi/ (if present) into data/uk_cos.json."""
    folder = DATA / "foi"
    files = sorted(folder.glob("*.xlsx")) if folder.exists() else []
    if not files:
        return
    try:
        import openpyxl
        wb = openpyxl.load_workbook(files[-1], read_only=True, data_only=True)
        out: dict[str, int] = {}
        for ws in wb.worksheets:
            header = None
            for row in ws.iter_rows(values_only=True):
                cells = [str(c).strip().lower() if c is not None else "" for c in row]
                if header is None:
                    if any("sponsor" in c or "organisation" in c for c in cells):
                        header = cells
                    continue
                name_i = next((i for i, c in enumerate(header) if "sponsor" in c or "organisation" in c), None)
                num_i = next((i for i, c in enumerate(header) if "cos" in c or "certificate" in c or "total" in c), None)
                if name_i is None or num_i is None or name_i >= len(row) or num_i >= len(row):
                    continue
                try:
                    n = int(float(row[num_i] or 0))
                except (TypeError, ValueError):
                    continue
                k = clean(str(row[name_i] or ""))
                if k:
                    out[k] = out.get(k, 0) + n
        if out:
            state.save("uk_cos.json", out)
    except Exception as e:
        print(f"FOI workbook not read: {e}")


def ensure_loaded() -> None:
    data = state.load("sponsor_registers.json")
    if not data or not any(data.get(c) for c in ("UK", "US", "NL")):
        download()
    if not state.path("uk_cos.json").exists():
        load_foi()


if __name__ == "__main__":
    download()
    load_foi()
    sys.exit(0)
