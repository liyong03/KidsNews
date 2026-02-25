# KidsNews — Claude Code Instructions

## What this project is
A daily news digest app for kids aged 10–14. A nightly pipeline fetches global news, filters it for age-appropriateness using an LLM, generates a reading brief and podcast audio, then delivers by email. Parents manage child profiles; kids just open their inbox.

See `PLAN.md` for the full architecture and `README.md` for setup instructions.

## Current build status
- **Day 1 (Foundation)** — complete: DB schema, config, models, init/seed scripts, 25 tests
- **Day 2 (News + Editorial)** — next: LLM provider abstraction, NewsAPI fetcher, editorial engine
- **Day 3 (Brief + Podcast + Email)** — planned
- **Day 4 (Runner + Scheduler + API)** — planned

## Project layout
```
kidsnews/
  config.py          # Settings dataclass, load_settings()
  database/
    schema.sql       # source of truth for all tables
    db.py            # init_db(), get_db() context manager
    models.py        # dataclasses: Parent, Child, RawArticle, Delivery…
  llm/               # provider abstraction (Day 2)
  pipeline/          # news_fetcher, editorial, brief_generator, etc. (Day 2–4)
  api/               # Flask parent admin API (Day 4)
  templates/         # Jinja2 email template (Day 3)
scripts/
  init_db.py         # create tables + seed topics
  seed_demo.py       # insert demo parent + child
tests/
  conftest.py        # sets mock env vars before any import
  test_foundation.py # Day 1 tests
```

## Commands to know
```bash
# Install dependencies
pip install -r requirements.txt

# Set up the database
python scripts/init_db.py

# Insert demo subscriber
python scripts/seed_demo.py

# Run all tests (no API keys required)
python -m pytest tests/ -v

# Run a specific test file
python -m pytest tests/test_foundation.py -v

# Run only integration tests (requires real API keys)
python -m pytest tests/ -v -m integration

# Inspect the database
sqlite3 kidsnews.db ".tables"
sqlite3 kidsnews.db "SELECT * FROM children;"
```

## Tech stack
- **Python 3.12**
- **LLM**: configurable — Anthropic Claude, OpenAI GPT, or MiniMax (set via `LLM_PROVIDER` env var)
- **News**: NewsAPI.org
- **TTS**: OpenAI TTS API
- **Email**: Resend
- **Database**: SQLite with WAL mode
- **Scheduler**: APScheduler
- **Web API**: Flask
- **Testing**: pytest + pytest-mock

## Environment variables
Only the key for the chosen `LLM_PROVIDER` is required alongside `NEWSAPI_KEY` and `RESEND_API_KEY`. LLM key validation is deferred to the provider factory — scripts like `init_db.py` work without it.

Copy `.env.example` → `.env` to get started.

## Coding conventions
- Use **dataclasses** for all data models (`kidsnews/database/models.py`)
- Use the **`get_db()` context manager** for all database access — never open a raw connection
- All pipeline steps receive a `db_path` or use `settings.database_path`; never hardcode paths
- Tests use **temporary SQLite databases** (`tempfile.NamedTemporaryFile`) — never the real `kidsnews.db`
- Mock all external APIs in unit tests; use `@pytest.mark.integration` for tests that call real APIs
- Integration tests are **skipped by default** (`pytest tests/ -v` will not run them)
- Never commit `.env` or `kidsnews.db`

## Testing rules
- **No real API keys needed** to run the standard test suite (`pytest tests/ -v`)
- `tests/conftest.py` sets mock env vars at module level before collection — do not remove it
- Each milestone gets its own test file: `test_foundation.py`, `test_news_fetcher.py`, `test_editorial.py`, etc.
- Always use `tempfile.NamedTemporaryFile(suffix=".db", delete=False)` for test DBs and clean up with `os.unlink()` in a `finally` block

## Database rules
- Schema is the source of truth: `kidsnews/database/schema.sql`
- Always use `CREATE TABLE IF NOT EXISTS` and `INSERT OR IGNORE` for idempotency
- Foreign keys are always enabled (`PRAGMA foreign_keys = ON`)
- The `deliveries` table has a `UNIQUE(child_id, delivery_date)` constraint — the pipeline must handle this gracefully (skip if already exists)

## LLM provider rules (Day 2+)
- All LLM calls go through `kidsnews/llm/base.py` — never import `anthropic` or `openai` directly in pipeline code
- Validate the LLM API key in `get_llm_provider()` (the factory), not in `load_settings()`
- Tool/function call schemas must be identical across providers — only the adapter translates formats
- MiniMax uses the OpenAI SDK pointed at `https://api.minimaxi.chat/v1`

## What not to do
- Do not add features beyond the current day's milestone
- Do not use `git add -A` or commit automatically
- Do not call `settings = load_settings()` inside a function body — import the module-level singleton
- Do not store audio files in the repo; the `audio/` directory is gitignored except for `.gitkeep`
