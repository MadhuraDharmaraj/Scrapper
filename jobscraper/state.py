"""Small helpers to read and write JSON state under data/."""
from __future__ import annotations

import json
from pathlib import Path

from .config import DATA


def load(name: str, default=None):
    path = DATA / name
    if not path.exists():
        return {} if default is None else default
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {} if default is None else default


def save(name: str, obj) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    path = DATA / name
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1, ensure_ascii=False, sort_keys=True, default=str)
    tmp.replace(path)


def path(name: str) -> Path:
    return DATA / name
