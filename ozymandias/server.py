"""FastAPI server: the wall, its JSON API, and the background schedule."""
from __future__ import annotations

import asyncio
import json
import logging
import sys
from contextlib import asynccontextmanager
from datetime import date, datetime

import uvicorn
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import analyze, cluster, db, embed, enrich, ingest
from .config import DATA_DIR, WEB_DIR, load_config
from .llm import LLMError, get_analyst, get_provider

log = logging.getLogger("ozymandias")


def _refresh() -> None:
    """Ingest and embed new articles."""
    conn = db.connect()
    try:
        result = ingest.run(conn)
        log.info("ingest: %s new articles", result["new"])
        embed.run(conn, get_provider())
    finally:
        conn.close()


def _daily() -> None:
    """Cluster, label, synthesize and score for today."""
    conn = db.connect()
    try:
        provider = get_provider()
        cluster.run(conn)
        enrich.run(conn)
        analyze.label(conn, provider)
        analyst = get_analyst()
        analyze.synthesize(conn, analyst)
        analyze.score(conn, analyst, provider)
        log.info("daily reading complete")
    finally:
        conn.close()


async def _scheduler() -> None:
    cfg = load_config()["schedule"]
    interval = cfg["ingest_minutes"] * 60
    hour, minute = (int(x) for x in cfg["daily_at"].split(":"))
    while True:
        try:
            await asyncio.to_thread(_refresh)
            now = datetime.now()
            conn = db.connect()
            has_reading = conn.execute(
                "SELECT 1 FROM readings WHERE day = ?", (date.today().isoformat(),)
            ).fetchone()
            conn.close()
            if not has_reading and (now.hour, now.minute) >= (hour, minute):
                await asyncio.to_thread(_daily)
        except LLMError as exc:
            log.warning("scheduled run skipped: %s", exc)
        except Exception:
            log.exception("scheduled run failed")
        await asyncio.sleep(interval)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    task = asyncio.create_task(_scheduler())
    yield
    task.cancel()


app = FastAPI(title="Ozymandias", lifespan=lifespan)


@app.middleware("http")
async def no_stale_cache(request, call_next):
    # Without this, browsers keep using old copies of wall.js and wall.css after an update.
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-cache"
    return response


def _day_or_latest(conn, day: str | None) -> str | None:
    if day:
        return day
    return conn.execute("SELECT MAX(day) FROM clusters").fetchone()[0]


@app.get("/api/days")
def days() -> list[str]:
    conn = db.connect()
    try:
        return [r[0] for r in conn.execute("SELECT DISTINCT day FROM clusters ORDER BY day DESC")]
    finally:
        conn.close()


@app.get("/api/wall")
def wall(day: str | None = None) -> dict:
    conn = db.connect()
    try:
        day = _day_or_latest(conn, day)
        screens = []
        for c in conn.execute(
            "SELECT * FROM clusters WHERE day = ? ORDER BY weight DESC", (day,)
        ).fetchall():
            articles = conn.execute(
                """SELECT a.title, a.url, a.source, a.image, a.published FROM articles a
                   JOIN cluster_articles ca ON ca.article_id = a.id
                   WHERE ca.cluster_id = ? ORDER BY a.published DESC LIMIT 12""",
                (c["id"],),
            ).fetchall()
            first_day = conn.execute(
                "SELECT MIN(day) FROM clusters WHERE story_id = ?", (c["story_id"],)
            ).fetchone()[0]
            screens.append(
                {
                    "story_id": c["story_id"],
                    "headline": c["headline"],
                    "summary": c["summary"],
                    "category": c["category"],
                    "region": c["region"],
                    "moods": json.loads(c["moods"] or "[]"),
                    "weight": c["weight"],
                    "n_articles": c["n_articles"],
                    "n_sources": c["n_sources"],
                    "first_seen": first_day,
                    "articles": [dict(a) for a in articles],
                }
            )
        return {"day": day, "screens": screens}
    finally:
        conn.close()


@app.get("/api/reading")
def reading(day: str | None = None) -> dict:
    conn = db.connect()
    try:
        day = _day_or_latest(conn, day)
        row = conn.execute("SELECT * FROM readings WHERE day = ?", (day,)).fetchone()
        if not row:
            return {"day": day, "reading": None}
        return {
            "day": day,
            "created": row["created"],
            "model": row["model"],
            "reading": json.loads(row["body"]),
        }
    finally:
        conn.close()


@app.get("/api/predictions")
def predictions() -> dict:
    conn = db.connect()
    try:
        rows = [
            dict(r)
            for r in conn.execute("SELECT * FROM predictions ORDER BY day DESC, id").fetchall()
        ]
        tally = {"hit": 0, "miss": 0, "unclear": 0, "open": 0}
        for r in rows:
            tally[r["outcome"] or "open"] += 1
        return {"predictions": rows, "tally": tally}
    finally:
        conn.close()


@app.get("/api/trends")
def trends(days: int = 14) -> dict:
    """Share of story coverage per category and per mood, for each of the last `days` days."""
    conn = db.connect()
    try:
        day_list = [
            r[0]
            for r in conn.execute(
                "SELECT DISTINCT day FROM clusters ORDER BY day DESC LIMIT ?", (days,)
            )
        ][::-1]
        category: dict[str, list[float]] = {}
        mood: dict[str, list[float]] = {}
        for i, day in enumerate(day_list):
            rows = conn.execute(
                "SELECT category, moods, n_articles FROM clusters WHERE day = ? AND headline IS NOT NULL",
                (day,),
            ).fetchall()
            total = sum(r["n_articles"] for r in rows) or 1
            for r in rows:
                share = r["n_articles"] / total
                category.setdefault(r["category"], [0.0] * len(day_list))[i] += share
                # A story's coverage counts once toward each mood it carries.
                for m in json.loads(r["moods"] or "[]"):
                    mood.setdefault(m, [0.0] * len(day_list))[i] += share
        def rank(series: dict[str, list[float]]) -> list[dict]:
            return sorted(
                ({"name": k, "shares": [round(x, 4) for x in v]} for k, v in series.items()),
                key=lambda s: s["shares"][-1],
                reverse=True,
            )
        return {"days": day_list, "categories": rank(category), "moods": rank(mood)}
    finally:
        conn.close()


@app.get("/")
def index() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")


app.mount("/", StaticFiles(directory=WEB_DIR), name="web")


def serve() -> None:
    if sys.stderr is None:
        # Started without a console (pythonw at login): send all output to a log file.
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        log_file = open(DATA_DIR / "server.log", "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = log_file
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per feed request otherwise
    cfg = load_config()["server"]
    uvicorn.run(app, host=cfg["host"], port=cfg["port"])
