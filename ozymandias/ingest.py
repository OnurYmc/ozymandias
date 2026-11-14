"""Pulls articles from RSS feeds and GDELT bulk files into SQLite."""
from __future__ import annotations

import calendar
import html
import io
import re
import sqlite3
import zipfile
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import feedparser
import httpx

from .config import load_config, load_feeds
from .db import get_meta, set_meta

USER_AGENT = "Mozilla/5.0 (compatible; news-wall/0.1)"
# GDELT publishes a bulk file of every article it saw, every 15 minutes, with no rate limit.
GDELT_LASTUPDATE = "http://data.gdeltproject.org/gdeltv2/lastupdate.txt"

_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")


def clean_text(text: str | None, limit: int = 600) -> str:
    """Strip HTML tags and entities, collapse whitespace, cap length."""
    if not text:
        return ""
    text = html.unescape(_TAG.sub(" ", text))
    return _WS.sub(" ", text).strip()[:limit]


_TRACKING = re.compile(r"^(utm_|at_|ref$|fbclid$|gclid$|cmpid$|ocid$|smid$|src$|traffic_source$)")


def normalize_url(url: str) -> str:
    """Drop the fragment and tracking parameters so they don't defeat dedupe."""
    parts = urlsplit(url.strip())
    query = urlencode(
        [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not _TRACKING.match(k)]
    )
    return urlunsplit((parts.scheme, parts.netloc.lower(), parts.path.rstrip("/"), query, ""))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _entry_time(entry) -> str:
    for key in ("published_parsed", "updated_parsed"):
        parsed = entry.get(key)
        if parsed:
            return datetime.fromtimestamp(calendar.timegm(parsed), timezone.utc).isoformat(
                timespec="seconds"
            )
    return _now()


def _entry_image(entry) -> str | None:
    for key in ("media_content", "media_thumbnail"):
        for item in entry.get(key) or []:
            if item.get("url"):
                return item["url"]
    for link in entry.get("links") or []:
        if link.get("rel") == "enclosure" and str(link.get("type", "")).startswith("image"):
            return link.get("href")
    return None


def parse_feed(content: bytes | str, source: str) -> list[dict]:
    """Turn raw feed content into article dicts."""
    articles = []
    for entry in feedparser.parse(content).entries:
        title = clean_text(entry.get("title"), 300)
        link = entry.get("link")
        if not title or not link:
            continue
        articles.append(
            {
                "url": normalize_url(link),
                "title": title,
                "summary": clean_text(entry.get("summary")),
                "source": source,
                "image": _entry_image(entry),
                "published": _entry_time(entry),
            }
        )
    return articles


def store_articles(conn: sqlite3.Connection, articles: list[dict]) -> int:
    """Insert articles, skipping URLs already stored. Returns how many were new."""
    before = conn.total_changes
    fetched = _now()
    conn.executemany(
        """INSERT OR IGNORE INTO articles (url, title, summary, source, image, published, fetched)
           VALUES (:url, :title, :summary, :source, :image, :published, :fetched)""",
        [{**a, "fetched": fetched} for a in articles],
    )
    conn.commit()
    return conn.total_changes - before


def fetch_rss(client: httpx.Client) -> tuple[list[dict], list[str]]:
    articles, failures = [], []
    for feed in load_feeds():
        try:
            resp = client.get(feed["url"])
            resp.raise_for_status()
            found = parse_feed(resp.content, feed["name"])
            if not found:
                failures.append(f"{feed['name']}: no entries")
            articles.extend(found)
        except httpx.HTTPError as exc:
            failures.append(f"{feed['name']}: {exc.__class__.__name__} {exc}")
    return articles, failures


_PAGE_TITLE = re.compile(r"<PAGE_TITLE>(.*?)</PAGE_TITLE>", re.S)

# Column positions in a GDELT GKG 2.1 row.
GKG_DATE, GKG_SOURCE, GKG_URL, GKG_IMAGE, GKG_EXTRAS, GKG_COLUMNS = 1, 3, 4, 18, 26, 27


def parse_gkg(text: str, limit: int | None = None) -> list[dict]:
    """Turn the tab-separated rows of a GDELT GKG file into article dicts."""
    articles = []
    for line in text.splitlines():
        fields = line.split("\t")
        if len(fields) < GKG_COLUMNS:
            continue
        url = fields[GKG_URL]
        match = _PAGE_TITLE.search(fields[GKG_EXTRAS])
        title = clean_text(match.group(1), 300) if match else ""
        if not title or not url.startswith("http"):
            continue
        try:
            published = (
                datetime.strptime(fields[GKG_DATE], "%Y%m%d%H%M%S")
                .replace(tzinfo=timezone.utc)
                .isoformat(timespec="seconds")
            )
        except ValueError:
            published = _now()
        articles.append(
            {
                "url": normalize_url(url),
                "title": title,
                "summary": "",
                "source": fields[GKG_SOURCE] or urlsplit(url).netloc,
                "image": fields[GKG_IMAGE] or None,
                "published": published,
            }
        )
        if limit and len(articles) >= limit:
            break
    return articles


def fetch_gdelt(client: httpx.Client, conn: sqlite3.Connection) -> tuple[list[dict], list[str]]:
    """Download the newest GDELT bulk file, unless it was already ingested."""
    cfg = load_config().get("gdelt", {})
    if not cfg.get("enabled"):
        return [], []
    try:
        listing = client.get(GDELT_LASTUPDATE)
        listing.raise_for_status()
        url = next(
            line.split()[-1] for line in listing.text.splitlines() if line.endswith(".gkg.csv.zip")
        )
        if get_meta(conn, "gdelt_last_file") == url:
            return [], []
        resp = client.get(url, timeout=120)
        resp.raise_for_status()
        with zipfile.ZipFile(io.BytesIO(resp.content)) as archive:
            text = archive.read(archive.namelist()[0]).decode("utf-8", "replace")
    except (httpx.HTTPError, StopIteration, zipfile.BadZipFile, IndexError) as exc:
        return [], [f"GDELT: {exc.__class__.__name__}"]
    set_meta(conn, "gdelt_last_file", url)
    return parse_gkg(text, cfg.get("max_records", 150)), []


def run(conn: sqlite3.Connection) -> dict:
    with httpx.Client(
        headers={"User-Agent": USER_AGENT}, timeout=20, follow_redirects=True
    ) as client:
        rss, rss_fail = fetch_rss(client)
        gdelt, gdelt_fail = fetch_gdelt(client, conn)
    new = store_articles(conn, rss + gdelt)
    return {
        "fetched": len(rss) + len(gdelt),
        "rss": len(rss),
        "gdelt": len(gdelt),
        "new": new,
        "failures": rss_fail + gdelt_fail,
    }
