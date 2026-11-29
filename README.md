# Ozymandias

A news wall that reads the zeitgeist.

In *Watchmen*, Adrian Veidt watches a wall of television screens, not to follow any one
story but to read the mood of the world and work out what comes next. This project is a
working version of that idea. It collects the day's global news, groups it into stories,
reads the themes and mood across all of them, and makes predictions that are logged and
later scored against what actually happened.

## What you get

- **The wall** — a grid of story cards, one per story, each with a news photo, its
  topic and how many outlets cover it. The two most covered stories get large cards.
  Click one for the summary and the headlines and links from each outlet.
- **The reading** — a daily analysis across all stories: the overall mood, the
  cross-cutting themes, and what is rising or fading compared with previous days.
- **Where attention went** — each topic's share of the day's coverage, and its change
  since the day before.
- **Predictions with a track record** — four or five specific, checkable claims a day,
  each with a confidence, a check-by date and its second-order effect. When the date
  arrives the claim is judged against later news as a hit, a miss or unclear. The wall
  shows the running tally, the judged predictions with their verdicts, and the open ones
  in order of due date.

## How it works

```
RSS feeds + GDELT ─► ingest ─► embed ─► cluster ─► enrich ─► label ─► synthesize ─► wall
                                                                         │
                                              predictions ◄──────────────┘
                                                   │
                                     score (on the check-by date)
```

| Stage | What it does | Runs on |
|---|---|---|
| `ingest` | Pulls the RSS feeds in `feeds.toml` and the newest GDELT bulk file; dedupes by URL | — |
| `embed` | Embeds each article's title and summary | Ollama (`nomic-embed-text`) |
| `cluster` | Groups the last 48 hours of articles into stories with HDBSCAN, and matches them to the previous day's stories so a story keeps its identity | CPU |
| `enrich` | Fetches the article text for the most central articles of each story | — |
| `label` | Gives each story a headline, summary, category, region and moods | Ollama (`qwen3:8b`) |
| `synthesize` | Reads across all stories, then makes predictions from that reading and its own track record | Claude, via Claude Code |
| `score` | For each prediction that is due, retrieves the most relevant articles published since it was made and judges it | Claude, via Claude Code |

Everything is stored in one SQLite file. The dashboard is plain HTML, CSS and JavaScript
served by FastAPI, with no build step.

### Models

The bulk work (embeddings and 25 story labels a day) runs on a local model, so it is free.
The two steps that need real reasoning, the reading and the scoring, run on Claude through
the [Claude Code](https://claude.com/claude-code) CLI in non-interactive mode. That uses
the Claude subscription you are logged in with, so no API key is needed and it amounts to a
handful of calls a day.

This is meant for personal use on your own machine, with your own login. Don't run it
as a service for other people on your subscription; for that, use an API key and
Anthropic's commercial terms.

Both are set in `config.toml`. Delete the `[analyst]` section to run everything on the
local model; expect noticeably weaker predictions if you do.

## Requirements

- Python 3.11 or newer
- [Ollama](https://ollama.com), with a GPU that fits an 8B model (about 6 GB of VRAM)
- Claude Code, logged in, for the `[analyst]` steps

Developed on Windows 11. Nothing in the code is Windows-specific apart from the
auto-start instructions below.

## Setup

```
ollama pull nomic-embed-text
ollama pull qwen3:8b

python -m venv .venv
.venv\Scripts\python -m pip install -e .[dev]
```

## Usage

```
.venv\Scripts\python -m ozymandias run-all    # one full pass through every stage
.venv\Scripts\python -m ozymandias serve      # the wall, plus the schedule
```

Then open **http://ozymandias.localhost:4747** (or `http://localhost:4747`).

While the server runs it ingests and embeds every 30 minutes, and once a day, after the
time set in `[schedule]`, it clusters, labels, writes the reading and scores any
predictions that are due.

Each stage can also be run alone, which is useful when tuning:

```
.venv\Scripts\python -m ozymandias ingest
.venv\Scripts\python -m ozymandias cluster
.venv\Scripts\python -m ozymandias synthesize
```

### Start at login (Windows)

Create a shortcut in the Startup folder (`shell:startup`) with:

- **Target:** `<project>\.venv\Scripts\pythonw.exe -m ozymandias serve`
- **Start in:** `<project>`

`pythonw` runs without a console window; output goes to `data\server.log`.

## Configuration

`config.toml`:

| Section | Key | Meaning |
|---|---|---|
| `[llm]` | `chat_model`, `embed_model` | Ollama models for labelling and embeddings |
| `[analyst]` | `provider`, `model` | Who writes the reading and scores predictions. `model` is a Claude Code model name: `opus`, `sonnet`, `haiku` or `fable` |
| `[pipeline]` | `window_hours` | How far back articles are clustered |
| | `max_clusters` | How many stories are labelled and shown |
| | `fulltext_per_story` | Article texts fetched per story before labelling |
| `[gdelt]` | `max_records` | Articles taken from each GDELT file. Clustering time grows steeply with volume |
| `[schedule]` | `ingest_minutes`, `daily_at` | Ingest interval, and the local time after which the daily run happens |
| `[server]` | `host`, `port` | Where the wall is served |

`feeds.toml` lists the RSS feeds. Add or remove `[[feed]]` entries freely; a feed that
fails is skipped and reported.

## Project layout

```
ozymandias/
  ingest.py     RSS and GDELT ingestion
  embed.py      embeddings
  cluster.py    story clustering and day-to-day story matching
  enrich.py     article text extraction
  analyze.py    labelling, the reading, predictions, scoring, and all prompts
  llm.py        model providers (Ollama, Claude Code)
  server.py     FastAPI app, JSON API and scheduler
  db.py         SQLite schema
web/            the wall (index.html, wall.css, wall.js; fonts/ holds the bundled fonts)
tests/          pytest tests for ingestion and clustering
```

Tests: `.venv\Scripts\python -m pytest`

## Limitations

- **English only.** Sources are English-language feeds and GDELT's English stream.
- **Predictions are judged once**, on their check-by date. An "unclear" verdict is final.
- **Evidence is only what was ingested.** If the server is off for some days, news from
  those days is missing when predictions are judged.
- **Story labels are model-written** from headlines and excerpts and are not fact-checked.
- **Nothing is pruned.** The database and log grow slowly without limit.

## Notes

- Only headlines, summaries, short excerpts and links are stored, and the wall links back
  to each source.
- The predictions are an experiment, not advice. The track record exists so their
  accuracy is measured rather than assumed.

## License

MIT, see `LICENSE`. The bundled fonts in `web/fonts/` (Inter, Space Grotesk and
JetBrains Mono) are under the SIL Open Font License 1.1; their licences sit next to them.
