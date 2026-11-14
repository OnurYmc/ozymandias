"""Embeds articles that have no vector yet."""
from __future__ import annotations

import sqlite3

import numpy as np

from .llm import Provider


def article_text(title: str, summary: str) -> str:
    # nomic-embed-text expects a task prefix; "clustering" suits grouping stories.
    return f"clustering: {title}. {summary}".strip()


def run(conn: sqlite3.Connection, provider: Provider, batch: int = 256) -> int:
    rows = conn.execute(
        """SELECT a.id, a.title, a.summary FROM articles a
           LEFT JOIN embeddings e ON e.article_id = a.id
           WHERE e.article_id IS NULL"""
    ).fetchall()
    for i in range(0, len(rows), batch):
        chunk = rows[i : i + batch]
        vectors = provider.embed([article_text(r["title"], r["summary"]) for r in chunk])
        conn.executemany(
            "INSERT OR REPLACE INTO embeddings (article_id, model, vector) VALUES (?, ?, ?)",
            [
                (r["id"], provider.embed_model, np.asarray(v, dtype=np.float32).tobytes())
                for r, v in zip(chunk, vectors)
            ],
        )
        conn.commit()
    return len(rows)
