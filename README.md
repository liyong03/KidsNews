# KidsNews

A daily news digest app for kids aged 10–14. A nightly pipeline fetches global news, filters it for age-appropriateness using an LLM, generates a 5–10 minute reading brief and a podcast, then delivers everything by email.

Parents manage child profiles and topic preferences. Kids just open their inbox.

---

## Project Status

| Milestone | Status |
|---|---|
| Day 1 — Foundation (DB, config, models) | ✅ Complete |
| Day 2 — News fetcher + LLM editorial engine | ✅ Complete |
| Day 3 — Brief generator + podcast + email | ✅ Complete |
| Day 4 — Pipeline runner + scheduler + API | ✅ Complete |
| Admin web UI | ✅ Complete |

---

## Services

The app runs as **two independent processes** sharing one SQLite database:

```
┌─────────────────────────────────────────────────────────┐
│  Service 1 — Scheduler                                  │
│  python -m kidsnews.scheduler                           │
│                                                         │
│  • Runs 24/7 in the background                          │
│  • Wakes up once a day at PIPELINE_HOUR UTC             │
│  • Fires the pipeline for all active children           │
│    in parallel (thread pool, default 10 workers)        │
│  • No HTTP port — pure background worker                │
└─────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────┐
│  Service 2 — Web Server (Flask)                         │
│  python -m kidsnews.api.app  (port 5001)                │
│                                                         │
│  • Serves the /admin/ UI in the browser                 │
│  • Serves the JSON API (/api/children, /api/login …)    │
│  • Only needed when managing profiles or viewing        │
│    delivery history — can be stopped otherwise          │
└─────────────────────────────────────────────────────────┘

Both share:   kidsnews.db (SQLite)  +  audio/  (MP3 files)
```

To check which services are currently running:
```bash
ps aux | grep -E "kidsnews|scheduler" | grep -v grep
```

---

## Architecture

```
APScheduler (PIPELINE_HOUR UTC)
        │
        ▼
┌─────────────────────────────────────────────────────┐
│  PipelineRunner.run_all_active_children()           │
│  (ThreadPoolExecutor, PIPELINE_MAX_WORKERS threads) │
│              │                                      │
│              ▼  per child                           │
│  run_for_child(child_id)                            │
│                                                     │
│  1. NewsFetcher       → NewsAPI.org                 │
│  2. EditorialEngine   → LLMProvider (tool-use)      │
│  3. BriefGenerator    → LLMProvider                 │
│  4. PodcastGenerator  → OpenAI TTS                  │
│  5. EmailSender       → Resend                      │
│  6. DeliveryLogger    → SQLite                      │
└─────────────────────────────────────────────────────┘
```

The LLM provider is **configurable** — switch between Anthropic (Claude), OpenAI (GPT), or MiniMax by changing one environment variable.

---

## Project Structure

```
KidsNews/
├── .env                          # your secrets (never commit)
├── .env.example                  # template — copy this to .env
├── requirements.txt
├── PLAN.md                       # full architecture & implementation plan
├── README.md
│
├── kidsnews/
│   ├── config.py                 # loads .env into a typed Settings dataclass
│   ├── database/
│   │   ├── schema.sql            # DDL for all 8 tables
│   │   ├── db.py                 # init_db() + get_db() context manager
│   │   └── models.py             # dataclasses: Parent, Child, RawArticle, Delivery…
│   ├── pipeline/                 # (Day 2–4)
│   ├── llm/                      # (Day 2) provider abstraction layer
│   ├── api/                      # (Day 4) Flask parent admin API
│   ├── templates/                # (Day 3) email HTML template
│   └── utils/
│
├── scripts/
│   ├── init_db.py                # create tables + seed topics
│   └── seed_demo.py              # insert a demo parent + child
│
├── tests/
│   ├── conftest.py               # sets mock env vars for testing
│   └── test_foundation.py        # 25 tests covering Day 1
│
└── audio/                        # local MP3 storage (created at runtime)
```

---

## Prerequisites

- Python 3.12+
- API keys for the services you want to use (see [Environment Variables](#environment-variables))

---

## Setup

### 1. Clone and create a virtual environment

```bash
git clone <your-repo-url>
cd KidsNews
python -m venv .venv
source .venv/bin/activate      # macOS / Linux
# .venv\Scripts\activate       # Windows
```

### 2. Install dependencies

```bash
pip install -r requirements.txt
```

### 3. Configure environment variables

```bash
cp .env.example .env
```

Open `.env` and fill in your keys. Only the key for your chosen `LLM_PROVIDER` is required:

```bash
# Choose one provider
LLM_PROVIDER=anthropic
LLM_MODEL=claude-sonnet-4-6
ANTHROPIC_API_KEY=sk-ant-...    # required if LLM_PROVIDER=anthropic

# Always required
NEWSAPI_KEY=...                 # newsapi.org — free tier works
RESEND_API_KEY=re_...           # resend.com — free tier works
```

### 4. Initialise the database

```bash
python scripts/init_db.py
```

Expected output:
```
Initialising database at: ./kidsnews.db
Tables created successfully.
Seeded 8 topics:
  science      → Science
  sports       → Sports
  ...
Done.
```

### 5. Create a demo subscriber (optional)

```bash
python scripts/seed_demo.py
```

This inserts a demo parent (`parent@demo.com`) and child (Alex, age 12, topics: Science + Space) for local testing. Safe to run multiple times — it skips creation if they already exist.

---

## Parent Guide

Parents are the account holders. Every parent account owns one or more child profiles. The admin web UI is the parent's main interface; the JSON API endpoints below are the underlying operations it relies on (and are also usable directly from any HTTP client or mobile app).

> **Note:** Account registration and child creation are done via the JSON API. Once your account and children exist, day-to-day management (editing profiles, viewing delivery history) is easier through the admin web UI at `/admin/`.

### 1. Register a parent account

```bash
curl -s -X POST http://localhost:5001/api/register \
  -H "Content-Type: application/json" \
  -d '{"email": "you@example.com", "password": "yourpassword", "full_name": "Your Name"}'
```

A successful response logs you in immediately and returns your new account:

```json
{"id": 1, "email": "you@example.com", "full_name": "Your Name"}
```

### 2. Log in (if you registered in a previous session)

```bash
curl -s -c cookies.txt -X POST http://localhost:5001/api/login \
  -H "Content-Type: application/json" \
  -d '{"email": "you@example.com", "password": "yourpassword"}'
```

Pass `-c cookies.txt` to save the session cookie and `-b cookies.txt` to reuse it in subsequent requests.

### 3. Add a child

```bash
curl -s -b cookies.txt -X POST http://localhost:5001/api/children \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Alex",
    "age": 12,
    "delivery_email": "alex@example.com",
    "timezone": "America/New_York",
    "topics": ["science", "space", "nature"]
  }'
```

Returns:

```json
{"id": 1, "name": "Alex", "age": 12, "delivery_email": "alex@example.com", "topics": ["science", "space", "nature"]}
```

Available topic slugs: `science`, `sports`, `world`, `nature`, `space`, `arts`, `history`, `health`.

### 4. Set a child's login password

This lets your child log in to update their own name and topics. The password must be at least 8 characters.

```bash
curl -s -b cookies.txt -X PUT http://localhost:5001/api/children/1 \
  -H "Content-Type: application/json" \
  -d '{"password": "alexpass99"}'
```

You can also set it when creating the child by including `"password": "..."` in the `POST /api/children` body above.

### 5. Edit a child's profile

Change any combination of name, age, delivery email, timezone, topics, or password:

```bash
curl -s -b cookies.txt -X PUT http://localhost:5001/api/children/1 \
  -H "Content-Type: application/json" \
  -d '{"name": "Alexander", "topics": ["science", "history"]}'
```

### 6. Use the admin web UI

For everyday management, the browser UI is easier than curl. Start the web server and open the dashboard:

```bash
python -c "from kidsnews.api.app import create_app; create_app().run(debug=True, port=5001)"
```

Open **http://localhost:5001/admin/** and log in with your parent email and password. From there you can:
- View all your children and their topic subscriptions
- Edit a child's name, age, email, timezone, and topics
- Browse past deliveries including the brief text, source articles, and podcast audio

---

## Child Guide

Kids log in with the email address set by their parent and the password their parent created for them.

### Log in

```bash
curl -s -c kid_cookies.txt -X POST http://localhost:5001/api/child/login \
  -H "Content-Type: application/json" \
  -d '{"delivery_email": "alex@example.com", "password": "alexpass99"}'
```

Returns:

```json
{"id": 1, "name": "Alex"}
```

If no password has been set yet: `{"error": "no password set — ask your parent"}`.

### View your profile

```bash
curl -s -b kid_cookies.txt http://localhost:5001/api/child/me
```

```json
{"id": 1, "name": "Alex", "age": 12, "topics": ["science", "space"]}
```

### Update your name or topics

```bash
# Change your display name
curl -s -b kid_cookies.txt -X PATCH http://localhost:5001/api/child/me \
  -H "Content-Type: application/json" \
  -d '{"name": "Alexander"}'

# Change your topic interests (replaces the current list)
curl -s -b kid_cookies.txt -X PATCH http://localhost:5001/api/child/me \
  -H "Content-Type: application/json" \
  -d '{"topics": ["sports", "health", "space"]}'

# Change both at once
curl -s -b kid_cookies.txt -X PATCH http://localhost:5001/api/child/me \
  -H "Content-Type: application/json" \
  -d '{"name": "Alexander", "topics": ["history", "arts"]}'
```

### Log out

```bash
curl -s -b kid_cookies.txt -X POST http://localhost:5001/api/child/logout
```

---

## Running the Pipeline

### Trigger a brief for one specific child

```bash
python scripts/run_pipeline_once.py --child-id 1
```

This runs the full pipeline for child ID 1:
1. Fetches news for their subscribed topics
2. Rates articles for age-appropriateness (LLM)
3. Generates the reading brief (LLM)
4. Generates the podcast MP3 (OpenAI TTS)
5. Sends the email (Resend)

To find a child's ID:
```bash
sqlite3 kidsnews.db "SELECT id, name FROM children;"
```

### Other options

```bash
# Generate but do NOT send the email (safe for testing)
python scripts/run_pipeline_once.py --child-id 1 --dry-run

# Run for a specific past date
python scripts/run_pipeline_once.py --child-id 1 --date 2026-02-23

# Run for all active children at once
python scripts/run_pipeline_once.py --all

# Combine flags
python scripts/run_pipeline_once.py --all --date 2026-02-23 --dry-run
```

> **Note:** If a delivery for that child and date already has status `sent` or `skipped`, the pipeline will skip it automatically. Delete the delivery row (or change its status) to force a re-run.

### Admin web UI

The admin panel lets you view and edit child profiles (name, age, delivery email, timezone, topics) and inspect past deliveries including the brief text, source articles, and podcast audio.

```bash
python -c "from kidsnews.api.app import create_app; create_app().run(debug=True, port=5001)"
```

Open **http://localhost:5001/admin/** — login with the parent account credentials (default demo: `parent@demo.com` / `demo1234`).

> **Note:** macOS reserves port 5000 for AirPlay. Use port 5001 or any other free port.

---

## Running the Services

### Service 1 — Scheduler

Runs the daily pipeline automatically at `PIPELINE_HOUR` UTC for all active children (parallel, thread pool).

**Keep running in the foreground** (Ctrl+C to stop):
```bash
python -m kidsnews.scheduler
```

**Keep running in the background** (survives closing the terminal):
```bash
nohup python -m kidsnews.scheduler > scheduler.log 2>&1 &
echo "Scheduler PID: $!"
```

**Watch the logs:**
```bash
tail -f scheduler.log
```

**Stop it:**
```bash
pkill -f kidsnews.scheduler
```

#### Choosing the right fire time

The scheduler runs at `PIPELINE_HOUR` in UTC. To find your UTC offset and set the right hour:

```bash
python -c "
from datetime import datetime, timezone
now = datetime.now(timezone.utc)
local = datetime.now()
offset = round((local - now.replace(tzinfo=None)).total_seconds() / 3600)
print(f'Current UTC:   {now.strftime(\"%H:%M\")}')
print(f'Current local: {local.strftime(\"%H:%M\")}  (UTC{offset:+d})')
print()
for local_h, label in [(6,'6 AM'),(21,'9 PM'),(22,'10 PM'),(23,'11 PM')]:
    print(f'  {label} local = PIPELINE_HOUR={(local_h - offset) % 24}')
"
```

Then set in `.env`:
```bash
PIPELINE_HOUR=5    # e.g. 9 PM local for UTC-8
PIPELINE_MINUTE=0
```

#### Parallel execution

All active children are processed in parallel using a thread pool (API calls are I/O-bound so threads are effective):

| Active children | Workers | Approx. time |
|---|---|---|
| 1–10 | 10 | ~1 min |
| 50 | 10 | ~5 min |
| 100 | 10 | ~8 min |
| 100 | 20 | ~4 min |

Tune with `PIPELINE_MAX_WORKERS` in `.env` (default: `10`).

---

### Service 2 — Web Server (Admin UI)

Serves the `/admin/` browser UI and the `/api/` JSON endpoints.

**Development:**
```bash
python -c "from kidsnews.api.app import create_app; create_app().run(debug=True, port=5001)"
```

**Background (same machine as scheduler):**
```bash
nohup python -c "from kidsnews.api.app import create_app; create_app().run(port=5001)" \
  > webserver.log 2>&1 &
```

> The web server is **optional** — the scheduler delivers emails without it. Only start it when you need to manage profiles or inspect deliveries.

---

## Running the Tests

No API keys are needed to run the tests. The test suite uses mocks for all external services.

```bash
# Run all tests
python -m pytest tests/ -v

# Run just the Day 1 foundation tests
python -m pytest tests/test_foundation.py -v
```

### What the tests cover

#### `TestSettings` (7 tests)
Verifies `config.py` behaviour under different environment setups.

| Test | What it checks |
|---|---|
| `test_loads_from_env` | Settings dataclass is populated correctly from env vars |
| `test_defaults_applied_when_optional_vars_absent` | Optional vars fall back to sensible defaults |
| `test_missing_newsapi_key_raises` | `ValueError` raised if `NEWSAPI_KEY` is absent |
| `test_missing_resend_key_raises` | `ValueError` raised if `RESEND_API_KEY` is absent |
| `test_missing_provider_api_key_does_not_raise_at_load_time` | LLM key validated lazily (not at import), so `init_db` works without it |
| `test_invalid_llm_provider_raises` | Unknown provider name raises `ValueError` |
| `test_all_three_providers_accepted` | `anthropic`, `openai`, `minimax` all accepted |

#### `TestDatabaseInit` (7 tests)
Verifies the schema and seed data using a temporary SQLite database.

| Test | What it checks |
|---|---|
| `test_creates_all_tables` | All 8 expected tables are created |
| `test_topics_seeded_with_correct_slugs` | Topics table has the right 8 slugs |
| `test_topics_seeded_count` | Exactly 8 topic rows |
| `test_init_is_idempotent` | Running `init_db()` twice does not duplicate rows |
| `test_foreign_keys_enforced` | Inserting an orphaned row raises `IntegrityError` |
| `test_deliveries_unique_constraint` | Two deliveries for the same child+date raises `IntegrityError` |
| `test_deliveries_status_check_constraint` | Invalid status value raises `IntegrityError` |

#### `TestGetDb` (2 tests)
Verifies the `get_db()` context manager's transaction behaviour.

| Test | What it checks |
|---|---|
| `test_commits_on_success` | Data persists after clean exit |
| `test_rolls_back_on_exception` | Data is rolled back when an exception is raised inside the block |

#### `TestModels` (5 tests)
Verifies dataclass defaults and field types.

| Test | What it checks |
|---|---|
| `test_child_dataclass_defaults` | `timezone`, `is_active`, `topics` default correctly |
| `test_child_dataclass_with_topics` | Topics list populates correctly |
| `test_delivery_defaults` | `status="pending"`, optional fields are `None` |
| `test_raw_article_fields` | Fields set correctly, `content_snippet` defaults to `""` |
| `test_editorial_rating_fields` | `flag_reason` defaults to `None` |

#### `TestSeedDemo` (4 tests)
Verifies the seed script logic inline (no subprocess needed).

| Test | What it checks |
|---|---|
| `test_seed_creates_parent` | Parent row has correct email and name |
| `test_seed_creates_child_with_correct_age` | Child row has name "Alex" and age 12 |
| `test_seed_creates_child_topics` | `child_topics` junction table has 2 rows |
| `test_seed_password_is_hashed` | Password stored as bcrypt hash, never plain text |

---

## Environment Variables

| Variable | Required | Default | Description |
|---|---|---|---|
| `LLM_PROVIDER` | No | `anthropic` | `anthropic` / `openai` / `minimax` |
| `LLM_MODEL` | No | `claude-sonnet-4-6` | Model name for your chosen provider |
| `ANTHROPIC_API_KEY` | If provider=anthropic | — | Anthropic API key |
| `OPENAI_API_KEY` | If provider=openai | — | OpenAI API key |
| `MINIMAX_API_KEY` | If provider=minimax | — | MiniMax API key |
| `NEWSAPI_KEY` | **Yes** | — | [newsapi.org](https://newsapi.org) key |
| `RESEND_API_KEY` | **Yes** | — | [resend.com](https://resend.com) key |
| `FROM_EMAIL` | No | `brief@kidsnews.app` | Sender address (must be verified in Resend) |
| `DATABASE_PATH` | No | `./kidsnews.db` | Path to SQLite database file |
| `AUDIO_DIR` | No | `./audio` | Directory for generated MP3 files |
| `ARTICLES_PER_TOPIC` | No | `5` | How many articles to fetch per topic |
| `MIN_AGE_SCORE` | No | `3` | Minimum LLM age-appropriateness score (1–5) |
| `MAX_ARTICLES_IN_BRIEF` | No | `6` | Max articles included in the daily brief |
| `TTS_VOICE` | No | `nova` | OpenAI TTS voice (`alloy`/`echo`/`nova`/`shimmer`/`fable`/`onyx`) |
| `PIPELINE_HOUR` | No | `6` | UTC hour to run the daily pipeline |
| `PIPELINE_MINUTE` | No | `0` | UTC minute to run the daily pipeline |
| `PIPELINE_MAX_WORKERS` | No | `10` | Max parallel threads for multi-child runs |
| `SECRET_KEY` | No | `change-me` | Flask session signing key |

---

## Database Schema

```
parents         — account holders (email, bcrypt password)
topics          — lookup table, seeded with 8 topic slugs
children        — child profiles (name, age, delivery email, timezone)
child_topics    — which topics each child subscribes to (many-to-many)
raw_articles    — articles fetched from NewsAPI (cached by URL hash)
editorial_ratings — LLM safety and age-appropriateness scores per article
deliveries      — one row per child per day (status, brief text, audio path)
delivery_articles — which articles were included in each delivery
```

---

## Available Topics

| Slug | Label |
|---|---|
| `science` | Science |
| `sports` | Sports |
| `world` | World Events |
| `nature` | Nature |
| `space` | Space |
| `arts` | Arts & Culture |
| `history` | History |
| `health` | Health |

---

## Troubleshooting

**`ValueError: Required environment variable 'NEWSAPI_KEY' is not set`**
→ You haven't created a `.env` file. Run `cp .env.example .env` and fill it in.

**`sqlite3.OperationalError: no such table`**
→ Run `python scripts/init_db.py` first.

**Tests fail with import errors**
→ Make sure your virtual environment is active and `pip install -r requirements.txt` has been run.

**`ResendError: The domain is not verified`**
→ Without a verified domain, Resend only allows sending from `onboarding@resend.dev` to your own Resend account email. Set `FROM_EMAIL=onboarding@resend.dev` in `.env` for local testing. Verify your domain at [resend.com/domains](https://resend.com/domains) for production.

**Delivery shows `status=failed` with an old error after a successful re-run**
→ The pipeline clears `error_message` on success, but old failures may have leftover values. Clear them with:
```bash
sqlite3 kidsnews.db "UPDATE deliveries SET error_message = NULL WHERE status = 'sent';"
```

**Dependency conflict warnings about `streamlit`**
→ These are from a pre-existing package in your Python environment and don't affect KidsNews. Safe to ignore.
