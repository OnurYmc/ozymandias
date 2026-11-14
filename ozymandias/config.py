"""Loads config.toml and feeds.toml from the project root."""
from __future__ import annotations

import tomllib
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
DB_PATH = DATA_DIR / "ozymandias.db"
WEB_DIR = ROOT / "web"


@lru_cache
def load_config() -> dict:
    with open(ROOT / "config.toml", "rb") as f:
        return tomllib.load(f)


@lru_cache
def load_feeds() -> list[dict]:
    with open(ROOT / "feeds.toml", "rb") as f:
        return tomllib.load(f).get("feed", [])
