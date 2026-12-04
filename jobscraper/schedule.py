"""Decide whether an email is due and how long to wait for the next run.

    python -m jobscraper.schedule due    -> prints true/false
    python -m jobscraper.schedule wait   -> sleeps until the next run start (max 5h50m)
"""
from __future__ import annotations

import sys
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from .config import DATA, config

MAX_WAIT = timedelta(hours=5, minutes=50)


def _slot_starts(now_utc: datetime, cfg: dict, days=(-1, 0, 1)) -> list[datetime]:
    tz = ZoneInfo(cfg.get("email_timezone", "Europe/London"))
    lead = timedelta(minutes=int(cfg.get("run_lead_minutes", 75)))
    local_today = now_utc.astimezone(tz).date()
    starts = []
    for d in days:
        day = local_today + timedelta(days=d)
        for t in cfg.get("email_times", ["00:00", "06:00", "12:00", "18:00"]):
            hh, mm = (int(x) for x in t.split(":"))
            local = datetime(day.year, day.month, day.day, hh, mm, tzinfo=tz)
            starts.append((local - lead).astimezone(timezone.utc))
    return sorted(starts)


def latest_slot_start(now_utc: datetime, cfg: dict | None = None) -> datetime:
    cfg = cfg or config()
    return max(s for s in _slot_starts(now_utc, cfg) if s <= now_utc)


def next_slot_start(now_utc: datetime, cfg: dict | None = None) -> datetime:
    cfg = cfg or config()
    return min(s for s in _slot_starts(now_utc, cfg) if s > now_utc)


def read_last_email() -> datetime | None:
    p = DATA / "last_email_utc"
    if not p.exists():
        return None
    try:
        dt = datetime.fromisoformat(p.read_text().strip())
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def write_last_email(when: datetime | None = None) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / "last_email_utc").write_text((when or datetime.now(timezone.utc)).isoformat())


def is_due(now_utc: datetime | None = None, last: datetime | None = None, cfg: dict | None = None) -> bool:
    now_utc = now_utc or datetime.now(timezone.utc)
    last = last if last is not None else read_last_email()
    if last is None:
        return True
    return last < latest_slot_start(now_utc, cfg)


def slot_index(now_utc: datetime | None = None) -> int:
    """Changes every 6 hours; used to rotate long lists."""
    now_utc = now_utc or datetime.now(timezone.utc)
    return int(now_utc.timestamp() // (6 * 3600))


def main(argv=None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    cmd = argv[0] if argv else "due"
    now = datetime.now(timezone.utc)
    if cmd == "due":
        print("true" if is_due(now) else "false")
        return 0
    if cmd == "wait":
        target = next_slot_start(now)
        wait = min(target - now, MAX_WAIT)
        print(f"Next run start {target.isoformat()}, sleeping {int(wait.total_seconds())}s", flush=True)
        time.sleep(max(0, wait.total_seconds()))
        return 0
    if cmd == "next":
        print(next_slot_start(now).isoformat())
        return 0
    print(f"unknown command {cmd}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
