from datetime import datetime, timezone

from jobscraper import healer as healer_mod
from jobscraper.healer import Healer


def _healer(monkeypatch, history, resting=None):
    saved = {}
    monkeypatch.setattr(healer_mod.state, "load", lambda name, default=None: (
        {"history": history, "careers_fail": {}, "resting": resting or {}} if name == "health.json" else (default or {})))
    monkeypatch.setattr(healer_mod.state, "save", lambda name, obj: saved.__setitem__(name, obj))
    h = Healer()
    monkeypatch.setattr(h, "write_report", lambda last: None)
    return h


def test_zero_streak_warns(monkeypatch):
    hist = [{"time": "t", "found": {"google": 0, "linkedin": 800, "startups": 0}, "errors": {}}] * 4
    h = _healer(monkeypatch, hist)
    h.found = {"google": 0, "linkedin": 790, "startups": 0}
    h.finish({})
    assert any(w.startswith("google found 0") for w in h.warnings)
    assert not any(w.startswith("startups") for w in h.warnings)   # 0 is normal for side searches
    assert not any(w.startswith("linkedin") for w in h.warnings)


def test_bad_resting_date_does_not_crash(monkeypatch):
    h = _healer(monkeypatch, [], resting={"Acme": "not a date", "Beta": "2999-01-01T00:00:00"})
    now = datetime(2026, 12, 5, tzinfo=timezone.utc)
    assert h.careers_resting("Acme", now) is False
    assert h.careers_resting("Beta", now) is True   # naive date read as UTC
