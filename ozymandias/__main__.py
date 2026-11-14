"""Command line: python -m ozymandias <command>"""
from __future__ import annotations

import argparse
import sys

from . import analyze, cluster, db, embed, enrich, ingest
from .llm import LLMError, get_analyst, get_provider


def cmd_ingest(conn, _provider) -> None:
    r = ingest.run(conn)
    print(f"ingest: {r['fetched']} fetched ({r['rss']} RSS, {r['gdelt']} GDELT), {r['new']} new")
    for failure in r["failures"]:
        print(f"  failed: {failure}")


def cmd_embed(conn, provider) -> None:
    print(f"embed: {embed.run(conn, provider)} articles embedded")


def cmd_cluster(conn, _provider) -> None:
    print(f"cluster: {cluster.run(conn)} stories")


def cmd_enrich(conn, _provider) -> None:
    print(f"enrich: {enrich.run(conn)} article texts fetched")


def cmd_label(conn, provider) -> None:
    print(f"label: {analyze.label(conn, provider)} stories labelled")


def cmd_synthesize(conn, _provider) -> None:
    analyst = get_analyst()
    reading = analyze.synthesize(conn, analyst)
    if reading is None:
        print("synthesize: no labelled stories for today")
    else:
        print(f"synthesize ({analyst.chat_model}): mood = {reading['mood']}")


def cmd_score(conn, provider) -> None:
    print(f"score: {analyze.score(conn, get_analyst(), provider)} predictions judged")


STAGES = {
    "ingest": cmd_ingest,
    "embed": cmd_embed,
    "cluster": cmd_cluster,
    "enrich": cmd_enrich,
    "label": cmd_label,
    "synthesize": cmd_synthesize,
    "score": cmd_score,
}
NEEDS_LLM = {"embed", "label", "score"}  # stages that use the bulk provider


def run_stages(names: list[str]) -> None:
    conn = db.connect()
    provider = get_provider() if NEEDS_LLM & set(names) else None
    for name in names:
        STAGES[name](conn, provider)
    conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(prog="ozymandias", description=__doc__)
    parser.add_argument("command", choices=[*STAGES, "run-all", "serve"])
    args = parser.parse_args()
    try:
        if args.command == "serve":
            from .server import serve

            serve()
        elif args.command == "run-all":
            run_stages(list(STAGES))
        else:
            run_stages([args.command])
    except LLMError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
