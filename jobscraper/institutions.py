"""Target employers: load institutions.csv (+ er_employers_suggested.csv) and match names."""
from __future__ import annotations

import csv
from dataclasses import dataclass

from .config import ROOT
from .models import norm_company

FILES = ["er_employers_suggested.csv", "institutions.csv"]
PRIORITY_SECTOR = "Research employer"


@dataclass
class Institution:
    name: str
    sector: str
    ticker: str = ""
    region: str = ""

    @property
    def priority(self) -> bool:
        return self.sector == PRIORITY_SECTOR


class Institutions:
    def __init__(self, items: list[Institution]):
        seen, uniq = set(), []
        for i in items:
            k = norm_company(i.name)
            if k and k not in seen:
                seen.add(k)
                uniq.append(i)
        # research employers first, so rotation reaches them sooner
        self.items = sorted(uniq, key=lambda i: (not i.priority,))
        self._by_key = {norm_company(i.name): i for i in self.items}

    @classmethod
    def load(cls, files=FILES) -> "Institutions":
        items = []
        for name in files:
            p = ROOT / name
            if not p.exists():
                continue
            with open(p, encoding="utf-8-sig", newline="") as f:
                for row in csv.DictReader(f):
                    n = (row.get("Institution") or "").strip()
                    if n:
                        items.append(Institution(n, (row.get("Sector") or "").strip(),
                                                 (row.get("Ticker") or "").strip(),
                                                 (row.get("Region") or "").strip()))
        return cls(items)

    def match(self, company: str) -> str | None:
        k = norm_company(company)
        if not k:
            return None
        if k in self._by_key:
            return self._by_key[k].name
        for ik, inst in self._by_key.items():
            if len(ik) >= 5 and (k.startswith(ik) or (len(k) >= 5 and ik.startswith(k))):
                return inst.name
        return None

    def names(self) -> list[str]:
        return [i.name for i in self.items]

    def __len__(self):
        return len(self.items)
