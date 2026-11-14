"""Groups recent articles into stories and keeps story identity across days."""
from __future__ import annotations

import sqlite3
from datetime import date, datetime, timedelta, timezone

import numpy as np
from sklearn.cluster import HDBSCAN

from .config import load_config

STORY_MATCH_THRESHOLD = 0.80  # cosine similarity between centroids


def normalize(vectors: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    return vectors / np.clip(norms, 1e-12, None)


def cluster_vectors(vectors: np.ndarray, min_cluster_size: int = 3) -> np.ndarray:
    """Return a label per vector; -1 means the article belongs to no story."""
    if len(vectors) < max(min_cluster_size, 2):
        return np.full(len(vectors), -1)
    # On unit vectors euclidean distance is monotonic in cosine distance.
    model = HDBSCAN(min_cluster_size=min_cluster_size, metric="euclidean", copy=True)
    return model.fit_predict(normalize(vectors))


def _previous_stories(conn: sqlite3.Connection, day: str) -> list[tuple[int, np.ndarray]]:
    prev = conn.execute("SELECT MAX(day) FROM clusters WHERE day < ?", (day,)).fetchone()[0]
    if not prev:
        return []
    rows = conn.execute("SELECT story_id, centroid FROM clusters WHERE day = ?", (prev,))
    return [(r["story_id"], np.frombuffer(r["centroid"], dtype=np.float32)) for r in rows]


def run(conn: sqlite3.Connection, day: str | None = None) -> int:
    cfg = load_config()["pipeline"]
    day = day or date.today().isoformat()
    since = (datetime.now(timezone.utc) - timedelta(hours=cfg["window_hours"])).isoformat(
        timespec="seconds"
    )
    rows = conn.execute(
        """SELECT a.id, a.source, e.vector FROM articles a
           JOIN embeddings e ON e.article_id = a.id
           WHERE a.published >= ?""",
        (since,),
    ).fetchall()
    if not rows:
        return 0

    vectors = normalize(np.stack([np.frombuffer(r["vector"], dtype=np.float32) for r in rows]))
    labels = cluster_vectors(vectors, cfg["min_cluster_size"])

    found = []
    for label in sorted(set(labels) - {-1}):
        idx = np.flatnonzero(labels == label)
        sources = {rows[i]["source"] for i in idx}
        centroid = normalize(vectors[idx].mean(axis=0, keepdims=True))[0]
        sims = vectors[idx] @ centroid
        found.append(
            {
                "article_ids": [rows[i]["id"] for i in idx],
                "sims": [float(s) for s in sims],
                "cohesion": float(sims.mean()),
                "n_sources": len(sources),
                "weight": float(len(idx) * len(sources)),
                "centroid": centroid.astype(np.float32),
            }
        )
    found.sort(key=lambda c: c["weight"], reverse=True)
    found = found[: cfg["max_clusters"]]

    previous = _previous_stories(conn, day)
    next_story = (conn.execute("SELECT MAX(story_id) FROM clusters").fetchone()[0] or 0) + 1
    used: set[int] = set()

    conn.execute("DELETE FROM clusters WHERE day = ?", (day,))
    for c in found:
        story_id = None
        best = STORY_MATCH_THRESHOLD
        for sid, centroid in previous:
            sim = float(c["centroid"] @ centroid)
            if sid not in used and sim >= best:
                story_id, best = sid, sim
        if story_id is None:
            story_id, next_story = next_story, next_story + 1
        used.add(story_id)
        cur = conn.execute(
            """INSERT INTO clusters
               (day, story_id, weight, n_articles, n_sources, centroid, cohesion)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (day, story_id, c["weight"], len(c["article_ids"]), c["n_sources"],
             c["centroid"].tobytes(), c["cohesion"]),
        )
        conn.executemany(
            "INSERT INTO cluster_articles (cluster_id, article_id, sim) VALUES (?, ?, ?)",
            [(cur.lastrowid, aid, sim) for aid, sim in zip(c["article_ids"], c["sims"])],
        )
    conn.commit()
    return len(found)
