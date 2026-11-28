"""LLM stages: label each story, synthesize the day's reading, score old predictions."""
from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timedelta, timezone

import numpy as np

from .config import load_config
from .embed import article_text
from .llm import LLMError, Provider

CATEGORIES = [
    "politics", "conflict", "economy", "business", "technology", "science",
    "health", "climate", "society", "culture", "sports", "disaster", "other",
]
MOODS = [
    "fear", "anger", "anxiety", "grief", "outrage", "uncertainty",
    "optimism", "relief", "pride", "excitement", "fatigue", "neutral",
]
MIN_CHECK_DAYS, MAX_CHECK_DAYS = 3, 30
EVIDENCE_ARTICLES = 25

LABEL_SCHEMA = {
    "type": "object",
    "properties": {
        "headline": {"type": "string"},
        "summary": {"type": "string"},
        "category": {"type": "string", "enum": CATEGORIES},
        "region": {"type": "string"},
        "moods": {"type": "array", "items": {"type": "string", "enum": MOODS}},
    },
    "required": ["headline", "summary", "category", "region", "moods"],
}

READING_SCHEMA = {
    "type": "object",
    "properties": {
        "mood": {"type": "string"},
        "overview": {"type": "string"},
        "themes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"name": {"type": "string"}, "detail": {"type": "string"}},
                "required": ["name", "detail"],
            },
        },
        "rising": {"type": "array", "items": {"type": "string"}},
        "fading": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["mood", "overview", "themes", "rising", "fading"],
}

PREDICTIONS_SCHEMA = {
    "type": "object",
    "properties": {
        "predictions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "current": {"type": "string"},
                    "claim": {"type": "string"},
                    "reasoning": {"type": "string"},
                    "implication": {"type": "string"},
                    "confidence": {"type": "number"},
                    "days_until_check": {"type": "integer"},
                },
                "required": [
                    "current", "claim", "reasoning", "implication", "confidence",
                    "days_until_check",
                ],
            },
        },
    },
    "required": ["predictions"],
}

SCORE_SCHEMA = {
    "type": "object",
    "properties": {
        "outcome": {"type": "string", "enum": ["hit", "miss", "unclear"]},
        "verdict": {"type": "string"},
    },
    "required": ["outcome", "verdict"],
}

LABEL_SYSTEM = (
    "You label news stories. You are given headlines from several outlets covering one story, "
    "and sometimes excerpts from the articles. Write a neutral headline of at most 12 words, a "
    "two- or three-sentence summary of what happened, the best category, the main country or "
    "region involved (or 'Global'), and one to three moods that the coverage conveys. Use only "
    "facts stated in the material; where headlines disagree, prefer the excerpts. Answer in JSON."
)

READING_SYSTEM = (
    "You are an analyst who reads the whole news landscape at once, the way a person might watch "
    "a wall of screens. You do not retell individual stories. You look across all of them for the "
    "underlying currents: what people are afraid of, hoping for, and paying attention to.\n"
    "Given today's top stories (with counts showing how widely each is covered) and readings from "
    "previous days, produce:\n"
    "- mood: two to four words for the overall mood.\n"
    "- overview: three or four sentences on what today's news says about the state of the world. "
    "Name specific stories; avoid generalities that would be true on any day.\n"
    "- themes: three to five cross-cutting currents. Each must connect at least two stories that "
    "are not obviously related, and say what links them.\n"
    "- rising and fading: currents gaining or losing attention compared with the previous "
    "readings. Leave both empty if there are no previous readings.\n"
    "Answer in JSON."
)

PREDICTIONS_SYSTEM = (
    "You are a forecaster. You are given today's reading of the news (its currents), the stories "
    "behind it, and your own track record. Make four or five predictions.\n"
    "Rules:\n"
    "- current: which current or story the prediction follows from.\n"
    "- claim: one specific event that either will or will not have happened by the deadline. A "
    "stranger reading the news on the deadline must be able to say yes or no. Do not put dates "
    "in the claim; the deadline is set by days_until_check "
    f"({MIN_CHECK_DAYS} to {MAX_CHECK_DAYS} days from today). Do not predict things that have "
    "already happened or been announced, or vague continuations such as 'tensions will "
    "persist'.\n"
    "- Each claim is a single condition. Do not join two events ('X happens, and only after "
    "Y') or describe how something happens as well as that it happens: if either half fails, "
    "the whole claim is a miss.\n"
    "- reasoning: why the stories make this more likely than usual.\n"
    "- implication: the second-order effect if the claim comes true. Name who or what is "
    "affected beyond the story itself: an industry, a price, a market, public behaviour, or "
    "another country. This is the most valuable part.\n"
    "- confidence: the probability from 0 to 1. Be calibrated. Specific events within a few "
    "weeks usually happen less often than they feel like they will: official bodies move "
    "slowly, summits end without agreements, and court cases take months. Use 0.8 or higher "
    "only when the event is already scheduled or nearly certain. If your track record shows "
    "more misses than your confidence implied, lower your numbers.\n"
    "- Spread the predictions across different currents, and include at least one about the "
    "economy, markets or an industry.\n"
    "Answer in JSON."
)

SCORE_SYSTEM = (
    "You judge whether a past prediction came true. You are given the prediction, the date it "
    "was made, and news published after that date. Answer 'hit' only if the later news clearly "
    "reports the predicted event happening. Answer 'miss' if the later news clearly contradicts "
    "it, or if the deadline has passed and the event is of a kind that would certainly have been "
    "reported but is absent. Answer 'unclear' if the news given does not settle it. Events "
    "already known when the prediction was made do not count as confirmation. Give a "
    "one-sentence verdict citing the evidence. Answer in JSON."
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------- label

def label(conn: sqlite3.Connection, provider: Provider, day: str | None = None) -> int:
    day = day or date.today().isoformat()
    clusters = conn.execute(
        "SELECT id FROM clusters WHERE day = ? AND headline IS NULL ORDER BY weight DESC", (day,)
    ).fetchall()
    done = 0
    for c in clusters:
        # The articles closest to the story's centre represent it best.
        articles = conn.execute(
            """SELECT a.title, a.summary, a.source, a.body FROM articles a
               JOIN cluster_articles ca ON ca.article_id = a.id
               WHERE ca.cluster_id = ? ORDER BY ca.sim DESC LIMIT 15""",
            (c["id"],),
        ).fetchall()
        lines = ["HEADLINES:"] + [
            f"- [{a['source']}] {a['title']}" + (f" — {a['summary'][:200]}" if a["summary"] else "")
            for a in articles
        ]
        excerpts = conn.execute(
            """SELECT a.source, a.body FROM articles a
               JOIN cluster_articles ca ON ca.article_id = a.id
               WHERE ca.cluster_id = ? AND length(a.body) >= 300
               ORDER BY ca.sim DESC LIMIT 2""",
            (c["id"],),
        ).fetchall()
        if excerpts:
            lines.append("\nEXCERPTS:")
            lines += [f"[{e['source']}] {e['body']}" for e in excerpts]
        try:
            out = provider.chat_json(LABEL_SYSTEM, "\n".join(lines), LABEL_SCHEMA)
        except LLMError as exc:
            if "invalid JSON" not in str(exc):
                raise
            continue  # leave unlabelled; a later run retries it
        conn.execute(
            """UPDATE clusters SET headline = ?, summary = ?, category = ?, region = ?, moods = ?
               WHERE id = ?""",
            (out["headline"], out["summary"], out["category"], out["region"],
             json.dumps(out["moods"][:3]), c["id"]),
        )
        conn.commit()
        done += 1
    return done


# ---------------------------------------------------------------- synthesize

def _stories_block(conn: sqlite3.Connection, day: str) -> str:
    rows = conn.execute(
        """SELECT c.story_id, c.headline, c.summary, c.category, c.region, c.moods,
                  c.n_articles, c.n_sources,
                  (SELECT MIN(day) FROM clusters f WHERE f.story_id = c.story_id) AS first_seen
           FROM clusters c WHERE c.day = ? AND c.headline IS NOT NULL ORDER BY c.weight DESC""",
        (day,),
    ).fetchall()
    return "\n".join(
        f"{i}. [{r['category']} / {r['region']}] {r['headline']} "
        f"({r['n_articles']} articles, {r['n_sources']} outlets; "
        f"{'new today' if r['first_seen'] == day else 'running since ' + r['first_seen']}; "
        f"mood: {', '.join(json.loads(r['moods'] or '[]'))})\n   {r['summary']}"
        for i, r in enumerate(rows, 1)
    )


def _track_record(conn: sqlite3.Connection) -> str:
    rows = conn.execute(
        """SELECT claim, confidence, outcome FROM predictions
           WHERE outcome IN ('hit', 'miss') ORDER BY scored_on DESC LIMIT 12"""
    ).fetchall()
    if not rows:
        return "(no predictions have been judged yet)"
    hits = sum(r["outcome"] == "hit" for r in rows)
    mean_conf = sum(r["confidence"] for r in rows) / len(rows)
    lines = [
        f"Of your last {len(rows)} judged predictions, {hits} came true "
        f"({hits / len(rows):.0%}); your average stated confidence was {mean_conf:.0%}."
    ]
    lines += [f"- {r['outcome'].upper()} ({r['confidence']:.0%}): {r['claim']}" for r in rows]
    return "\n".join(lines)


def synthesize(conn: sqlite3.Connection, provider: Provider, day: str | None = None) -> dict | None:
    cfg = load_config()["pipeline"]
    day = day or date.today().isoformat()
    stories = _stories_block(conn, day)
    if not stories:
        return None

    history = conn.execute(
        "SELECT day, body FROM readings WHERE day < ? ORDER BY day DESC LIMIT ?",
        (day, cfg["history_days"]),
    ).fetchall()
    past = []
    for h in reversed(history):
        body = json.loads(h["body"])
        themes = "; ".join(t["name"] for t in body.get("themes", []))
        past.append(f"{h['day']}: mood: {body.get('mood', '')}. Themes: {themes}")

    # Step 1: read the currents.
    reading = provider.chat_json(
        READING_SYSTEM,
        f"Today is {day}.\n\nPREVIOUS READINGS:\n"
        + ("\n".join(past) if past else "(none yet)")
        + f"\n\nTODAY'S TOP STORIES:\n{stories}",
        READING_SCHEMA,
    )

    # Step 2: predict from the currents, with the track record for calibration.
    currents = "\n".join(f"- {t['name']}: {t['detail']}" for t in reading["themes"])
    still_open = conn.execute(
        "SELECT claim FROM predictions WHERE outcome IS NULL AND day < ?", (day,)
    ).fetchall()
    open_block = "\n".join(f"- {r['claim']}" for r in still_open) or "(none)"
    predicted = provider.chat_json(
        PREDICTIONS_SYSTEM,
        f"Today is {day}.\n\nCURRENTS:\n{currents}\n\nRISING: {'; '.join(reading['rising']) or '-'}"
        f"\n\nSTORIES:\n{stories}\n\nYOUR TRACK RECORD:\n{_track_record(conn)}"
        f"\n\nPREDICTIONS STILL OPEN (do not repeat these):\n{open_block}",
        PREDICTIONS_SCHEMA,
    )

    conn.execute(
        "INSERT OR REPLACE INTO readings (day, created, model, body) VALUES (?, ?, ?, ?)",
        (day, _now(), provider.chat_model, json.dumps(reading)),
    )
    conn.execute("DELETE FROM predictions WHERE day = ? AND outcome IS NULL", (day,))
    base = date.fromisoformat(day)
    for p in predicted["predictions"][:5]:
        days = min(max(int(p["days_until_check"]), MIN_CHECK_DAYS), MAX_CHECK_DAYS)
        conn.execute(
            """INSERT INTO predictions (day, claim, reasoning, implication, confidence, check_by)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (day, p["claim"], p["reasoning"], p["implication"],
             min(max(float(p["confidence"]), 0.0), 1.0),
             (base + timedelta(days=days)).isoformat()),
        )
    conn.commit()
    return reading


# ---------------------------------------------------------------- score

def _evidence(conn: sqlite3.Connection, embedder: Provider, prediction: sqlite3.Row) -> str:
    """Articles published after the prediction was made that are most similar to its claim."""
    made = conn.execute(
        "SELECT created FROM readings WHERE day = ?", (prediction["day"],)
    ).fetchone()
    since = made["created"] if made else prediction["day"] + "T23:59:59"
    rows = conn.execute(
        """SELECT a.title, a.summary, a.source, a.published, e.vector FROM articles a
           JOIN embeddings e ON e.article_id = a.id WHERE a.published > ?""",
        (since,),
    ).fetchall()
    if not rows:
        return ""
    claim = np.asarray(embedder.embed([article_text(prediction["claim"], "")])[0], dtype=np.float32)
    vectors = np.stack([np.frombuffer(r["vector"], dtype=np.float32) for r in rows])
    sims = (vectors @ claim) / (
        np.linalg.norm(vectors, axis=1) * np.linalg.norm(claim) + 1e-12
    )
    top = np.argsort(sims)[::-1][:EVIDENCE_ARTICLES]
    return "\n".join(
        f"- ({rows[i]['published'][:10]}, {rows[i]['source']}) {rows[i]['title']}"
        + (f" — {rows[i]['summary'][:200]}" if rows[i]["summary"] else "")
        for i in top
    )


def score(
    conn: sqlite3.Connection, provider: Provider, embedder: Provider, day: str | None = None
) -> int:
    """Judge open predictions whose check-by date has arrived. `embedder` finds the evidence;
    `provider` judges it."""
    day = day or date.today().isoformat()
    due = conn.execute(
        "SELECT * FROM predictions WHERE outcome IS NULL AND check_by <= ?", (day,)
    ).fetchall()
    for p in due:
        evidence = _evidence(conn, embedder, p)
        prompt = (
            f"PREDICTION (made {p['day']}, deadline {p['check_by']}, today is {day}):\n"
            f"{p['claim']}\n\n"
            f"MOST RELEVANT NEWS PUBLISHED AFTER {p['day']}:\n{evidence or '(none)'}"
        )
        out = provider.chat_json(SCORE_SYSTEM, prompt, SCORE_SCHEMA)
        conn.execute(
            "UPDATE predictions SET outcome = ?, verdict = ?, scored_on = ? WHERE id = ?",
            (out["outcome"], out["verdict"], day, p["id"]),
        )
        conn.commit()
    return len(due)
