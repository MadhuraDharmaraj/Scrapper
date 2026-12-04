"""Load YAML configuration from the repository root."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(os.environ.get("SCRAPER_ROOT", Path(__file__).resolve().parent.parent))
DATA = ROOT / "data"
OUT = ROOT / "out"


def load_yaml(name: str, default=None):
    path = ROOT / name
    if not path.exists():
        return {} if default is None else default
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or ({} if default is None else default)


@lru_cache(maxsize=1)
def config() -> dict:
    return load_yaml("config.yaml")


@lru_cache(maxsize=1)
def roles() -> dict:
    return load_yaml("roles.yaml")
