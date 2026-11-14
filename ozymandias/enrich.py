"""Fetches article text for the most central articles of each story, so labels rest on more
than headlines."""
from __future__ import annotations

import html
import re
import sqlite3
from datetime import date

import httpx

from .config import load_config
from .ingest import USER_AGENT

BODY_LIMIT = 1500
_DROP = re.compile(r"<(script|style|noscript|figure|nav|footer|header|aside|form)\b.*?</\1>", re.S | re.I)
_PARA = re.compile(r"<p\b[^>]*>(.*?)</p>", re.S | re.I)
_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")


def extract_text(page: str, limit: int = BODY_LIMIT) -> str:
    """Pull the leading paragraphs of prose out of an HTML page."""
    page = _DROP.sub(" ", page)
    paragraphs = []
    total = 0
    for raw in _PARA.findall(page):
        text = _WS.sub(" ", html.unescape(_TAG.sub(" ", raw))).strip()
        if len(text) < 80:  # captions, bylines, cookie notices
            continue
        paragraphs.append(text)
        total += len(text)
        if total >= limit:
            break
    return " ".join(paragraphs)[:limit]


def run(conn: sqlite3.Connection, day: str | None = None) -> int:
    per_story = load_config()["pipeline"].get("fulltext_per_story", 2)
    day = day or date.today().isoformat()
    fetched = 0
    with httpx.Client(
        headers={"User-Agent": USER_AGENT}, timeout=15, follow_redirects=True
    ) as client:
        for c in conn.execute("SELECT id FROM clusters WHERE day = ?", (day,)).fetchall():
            have = conn.execute(
                """SELECT COUNT(*) FROM articles a JOIN cluster_articles ca ON ca.article_id = a.id
                   WHERE ca.cluster_id = ? AND a.body IS NOT NULL AND a.body != ''""",
                (c["id"],),
            ).fetchone()[0]
            candidates = conn.execute(
                """SELECT a.id, a.url FROM articles a
                   JOIN cluster_articles ca ON ca.article_id = a.id
                   WHERE ca.cluster_id = ? AND a.body_tried = 0
                   ORDER BY ca.sim DESC LIMIT ?""",
                (c["id"], per_story * 3),
            ).fetchall()
            for a in candidates:
                if have >= per_story:
                    break
                body = ""
                try:
                    resp = client.get(a["url"])
                    if resp.status_code == 200 and "html" in resp.headers.get("content-type", ""):
                        body = extract_text(resp.text)
                except httpx.HTTPError:
                    pass
                conn.execute(
                    "UPDATE articles SET body = ?, body_tried = 1 WHERE id = ?", (body, a["id"])
                )
                conn.commit()
                if len(body) >= 300:
                    have += 1
                    fetched += 1
    return fetched
