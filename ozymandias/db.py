"""SQLite schema and connection helper."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from .config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS articles (
    id          INTEGER PRIMARY KEY,
    url         TEXT NOT NULL UNIQUE,
    title       TEXT NOT NULL,
    summary     TEXT NOT NULL DEFAULT '',
    source      TEXT NOT NULL,
    image       TEXT,
    published   TEXT NOT NULL,          -- ISO 8601 UTC
    fetched     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_articles_published ON articles(published);

CREATE TABLE IF NOT EXISTS embeddings (
    article_id  INTEGER PRIMARY KEY REFERENCES articles(id) ON DELETE CASCADE,
    model       TEXT NOT NULL,
    vector      BLOB NOT NULL           -- float32 bytes
);

CREATE TABLE IF NOT EXISTS clusters (
    id          INTEGER PRIMARY KEY,
    day         TEXT NOT NULL,          -- YYYY-MM-DD the clustering ran for
    story_id    INTEGER NOT NULL,       -- stable across days for the same story
    weight      REAL NOT NULL,
    n_articles  INTEGER NOT NULL,
    n_sources   INTEGER NOT NULL,
    centroid    BLOB NOT NULL,
    headline    TEXT,
    summary     TEXT,
    category    TEXT,
    region      TEXT,
    moods       TEXT                    -- JSON list
);
CREATE INDEX IF NOT EXISTS idx_clusters_day ON clusters(day);

CREATE TABLE IF NOT EXISTS cluster_articles (
    cluster_id  INTEGER NOT NULL REFERENCES clusters(id) ON DELETE CASCADE,
    article_id  INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
    PRIMARY KEY (cluster_id, article_id)
);

CREATE TABLE IF NOT EXISTS readings (
    day         TEXT PRIMARY KEY,
    created     TEXT NOT NULL,
    model       TEXT NOT NULL,
    body        TEXT NOT NULL           -- JSON: mood, themes, rising, fading
);

CREATE TABLE IF NOT EXISTS predictions (
    id          INTEGER PRIMARY KEY,
    day         TEXT NOT NULL,          -- day the prediction was made
    claim       TEXT NOT NULL,
    reasoning   TEXT NOT NULL,
    confidence  REAL NOT NULL,          -- 0..1
    check_by    TEXT NOT NULL,          -- YYYY-MM-DD
    outcome     TEXT,                   -- hit | miss | unclear | NULL while open
    verdict     TEXT,
    scored_on   TEXT
);
CREATE INDEX IF NOT EXISTS idx_predictions_day ON predictions(day);

CREATE TABLE IF NOT EXISTS meta (
    key         TEXT PRIMARY KEY,
    value       TEXT NOT NULL
);
"""

# Columns added after the first version: (table, column, type).
MIGRATIONS = [
    ("articles", "body", "TEXT"),                 # extracted article text, top stories only
    ("articles", "body_tried", "INTEGER NOT NULL DEFAULT 0"),
    ("cluster_articles", "sim", "REAL"),          # cosine similarity to the story centroid
    ("clusters", "cohesion", "REAL"),             # mean similarity of members to the centroid
    ("predictions", "implication", "TEXT"),       # second-order effect if the claim comes true
]


def _migrate(conn: sqlite3.Connection) -> None:
    for table, column, ctype in MIGRATIONS:
        existing = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
        if column not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ctype}")
    conn.commit()


def get_meta(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, value))
    conn.commit()


def connect(path: Path | str | None = None) -> sqlite3.Connection:
    path = Path(path) if path else DB_PATH
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.executescript(SCHEMA)
    _migrate(conn)
    return conn
