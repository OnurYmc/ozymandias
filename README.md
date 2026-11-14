# Ozymandias

A news wall that reads the zeitgeist. It ingests the day's global news, groups it into
stories, reads the mood and themes across all of them, and makes logged predictions that
are scored when they come due.

## How it works

| Stage | What it does |
|---|---|
| `ingest` | Pulls the RSS feeds in `feeds.toml` and the latest GDELT bulk file into SQLite |
| `embed` | Embeds each article's title and summary |
| `cluster` | Groups the last 48 hours of articles into stories |
| `enrich` | Fetches article text for the most central articles of each story |
| `label` | Gives each story a headline, summary, category, region and moods |
| `synthesize` | Reads across all stories: mood, themes, what is rising and fading, predictions |
| `score` | Judges predictions whose check-by date has arrived, against later news |

Embeddings and labelling run on a local model through [Ollama](https://ollama.com). The
reading, predictions and scoring run on Claude through the Claude Code CLI, which uses a
Claude subscription login (no API key). Both are set in `config.toml`; delete the
`[analyst]` section to run everything locally.

## Setup

Requires Python 3.11+, Ollama, and (for the `[analyst]` section) Claude Code logged in.

```
ollama pull nomic-embed-text
ollama pull qwen3:8b
python -m venv .venv
.venv\Scripts\python -m pip install -e .[dev]
```

## Running

```
.venv\Scripts\python -m ozymandias run-all    # one full pass
.venv\Scripts\python -m ozymandias serve      # the wall, plus the schedule
```

The wall is served at http://ozymandias.localhost:4747 (port set in `config.toml`). While
the server runs it ingests every 30 minutes and produces the daily reading after the time
set in `[schedule]`. Each stage can also be run on its own, e.g. `python -m ozymandias ingest`.

Tests: `.venv\Scripts\python -m pytest`

## Notes

- All state is in `data/ozymandias.db`, which is not committed.
- Only headlines, summaries, short excerpts and links are stored; the wall links back to
  the source.
- Predictions are for interest, not advice. The track record on the wall shows how often
  they come true.
