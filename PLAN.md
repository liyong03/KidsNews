# KidsNews — Architecture & Implementation Plan

## Context
Build a daily news digest app for kids aged 10–14. Parents manage child profiles and topic preferences. A nightly pipeline fetches global news, filters for kid-appropriateness using an LLM, generates a reading brief + podcast audio, and delivers via email. MVP = email delivery only; web UI is minimal (parent admin only).

The LLM provider is **configurable** — the pipeline is not tied to any single vendor. Supported providers: Anthropic (Claude), OpenAI (GPT), MiniMax. Switch by changing one env var.

---

## Key Design Decisions

### Pipeline vs. LLM Agent
**Use a structured pipeline, not a free-running agent.** The pipeline calls the LLM at two defined steps (rating + writing). This gives:
- Deterministic, auditable daily output (parents can trust 6 AM delivery)
- Bounded, predictable API costs (~$0.05/child/day)
- Clear error attribution per stage

The LLM is used as a **structured decision engine** via tool/function calling (not as an autonomous agent), which is the right level of intelligence for this task.

### Configurable LLM Provider
The pipeline is **provider-agnostic**. A thin abstraction layer (`kidsnews/llm/`) wraps each vendor SDK behind a common `LLMProvider` interface. The active provider is set with `LLM_PROVIDER` in `.env`.

| Provider | Mechanism | Notes |
|---|---|---|
| `anthropic` | Native `tool_use` blocks | Default; `claude-sonnet-4-6` recommended |
| `openai` | `tool_calls` (function calling) | GPT-4o or GPT-4o-mini |
| `minimax` | OpenAI-compatible API via `base_url` | Uses OpenAI SDK pointed at MiniMax endpoint |

All three providers support structured JSON output via their respective tool/function-calling formats, so the editorial and brief-generation logic is identical regardless of provider.

### Content Safety
Claude batch-rates all fetched articles in a **single API call** with a `rate_articles` tool schema returning per-article structured JSON. One call instead of 20–30 individual calls; Claude also gains cross-article context.

### Brief Structure (1,200 words ≈ 6 min read, FK Grade 6–8)
```
## Good Morning, {name}!
### Today's Top Story        (200 words)
### In The News Today        (3-4 stories × 120 words)
### Cool Science/Arts Corner (100 words, lighter tone)
### Word of the Day          (vocab from today's news)
### Think About It           (one family discussion question)
```

---

## Architecture

```
APScheduler (6 AM UTC)
        │
        ▼
┌─────────────────────────────────────────────────┐
│  PipelineRunner.run_for_child(child_id)         │
│                                                 │
│  1. NewsFetcher       → NewsAPI.org             │
│  2. EditorialEngine   → LLMProvider (tool-use)  │
│  3. BriefGenerator    → LLMProvider             │
│  4. PodcastGenerator  → OpenAI TTS              │
│  5. EmailSender       → Resend                  │
│  6. DeliveryLogger    → SQLite                  │
└─────────────────────────────────────────────────┘
         │
         │ LLMProvider (resolved from LLM_PROVIDER env var)
         ▼
┌──────────────────────────────────────┐
│  kidsnews/llm/                       │
│  ┌────────────────┐  base.py         │
│  │  LLMProvider   │  (abstract)      │
│  │  (ABC)         │                  │
│  └───────┬────────┘                  │
│          │                           │
│   ┌──────┼──────────────┐            │
│   ▼      ▼              ▼            │
│ anthropic openai     minimax         │
│ .py      .py         .py             │
│ (Claude) (GPT-4o)   (OpenAI SDK +   │
│                      MiniMax URL)    │
└──────────────────────────────────────┘

External APIs: NewsAPI · LLM provider of choice · OpenAI TTS · Resend
Storage:       SQLite (data) + local audio/ dir (MVP)
```

---

## Project Structure

```
KidsNews/
├── .env / .env.example
├── requirements.txt
├── PLAN.md
├── kidsnews/
│   ├── config.py                  # typed Settings from .env
│   ├── llm/                       # ★ provider abstraction layer
│   │   ├── __init__.py            # get_llm_provider() factory
│   │   ├── base.py                # LLMProvider ABC + LLMResponse dataclass
│   │   ├── anthropic.py           # Anthropic adapter (tool_use blocks)
│   │   ├── openai.py              # OpenAI adapter (tool_calls)
│   │   └── minimax.py             # MiniMax adapter (OpenAI SDK + base_url)
│   ├── database/
│   │   ├── schema.sql             # DDL — write first
│   │   ├── db.py                  # get_db() context manager
│   │   └── models.py              # dataclasses: Parent, Child, Delivery…
│   ├── pipeline/
│   │   ├── runner.py              # ★ core orchestrator
│   │   ├── news_fetcher.py        # NewsAPI → List[RawArticle]
│   │   ├── editorial.py           # ★ Claude tool-use filter/select
│   │   ├── brief_generator.py     # ★ Claude → BriefOutput
│   │   ├── podcast_generator.py   # OpenAI TTS → .mp3
│   │   └── email_sender.py        # Resend → message_id
│   ├── scheduler.py               # APScheduler cron job
│   ├── api/
│   │   ├── app.py                 # Flask app factory
│   │   ├── auth.py                # /register /login /logout
│   │   └── children.py            # CRUD + /test-send
│   ├── templates/
│   │   ├── email_brief.html       # ★ inline-CSS Jinja2 email
│   │   └── email_brief_text.txt
│   └── utils/
│       ├── logging.py
│       └── storage.py             # audio save/upload
├── scripts/
│   ├── init_db.py                 # create tables + seed topics
│   ├── seed_demo.py               # insert test parent+child
│   └── run_pipeline_once.py       # manual trigger --child-id N
├── tests/
│   ├── fixtures/sample_articles.json
│   └── test_editorial.py / test_pipeline_runner.py …
└── audio/                         # local MP3 storage (MVP)
```

★ = highest-priority / most complex files

---

## Database Schema (SQLite)

```sql
parents         (id, email, password_hash, full_name, created_at, is_active)
topics          (id, slug, label)                        -- seeded at init
children        (id, parent_id, name, age, delivery_email, timezone, is_active, created_at)
child_topics    (child_id, topic_id)                     -- m:m
raw_articles    (id, news_api_id UNIQUE, topic_slug, title, source_name, url, content_snippet, fetched_at)
editorial_ratings (id, raw_article_id, is_safe, age_score 1-5, simplified_headline, flag_reason, rated_at)
deliveries      (id, child_id, delivery_date, status, brief_text, audio_file_path, email_message_id, error_message, started_at, completed_at)
                 UNIQUE(child_id, delivery_date)
delivery_articles (delivery_id, raw_article_id, display_order)
```

---

## LLM Integration Details

### Provider Abstraction (`kidsnews/llm/`)

```python
# kidsnews/llm/base.py
@dataclass
class LLMResponse:
    text: str               # raw text (for brief generation)
    tool_calls: list[dict]  # parsed tool/function call results
    model: str              # model used (for logging)
    usage: dict             # {input_tokens, output_tokens}

class LLMProvider(ABC):
    @abstractmethod
    def complete(
        self,
        system: str,
        messages: list[dict],       # [{"role": "user", "content": "..."}]
        tools: list[dict] | None,   # JSON schema tool definitions
        temperature: float = 0.3,
        max_tokens: int = 4096,
    ) -> LLMResponse: ...
```

```python
# kidsnews/llm/__init__.py
def get_llm_provider() -> LLMProvider:
    provider = settings.llm_provider   # from LLM_PROVIDER env var
    if provider == "anthropic":
        return AnthropicProvider(api_key=settings.anthropic_api_key, model=settings.llm_model)
    elif provider == "openai":
        return OpenAIProvider(api_key=settings.openai_api_key, model=settings.llm_model)
    elif provider == "minimax":
        return MiniMaxProvider(api_key=settings.minimax_api_key, model=settings.llm_model)
    raise ValueError(f"Unknown LLM provider: {provider}")
```

Each adapter translates between the common interface and the vendor's SDK:

| Adapter | Tool-use mechanism | SDK |
|---|---|---|
| `AnthropicProvider` | `tools=` + parses `tool_use` content blocks | `anthropic` |
| `OpenAIProvider` | `tools=` + parses `tool_calls` on `choice` | `openai` |
| `MiniMaxProvider` | Same as OpenAI with `base_url="https://api.minimaxi.chat/v1"` | `openai` |

### Step 2 — Editorial Engine (`editorial.py`)
- **Tool name**: `rate_articles`
- **Input**: array of `{article_id, title, snippet}`
- **Output per article**: `{article_id, is_safe: bool, age_score: 1-5, simplified_headline, flag_reason?}`
- **Filter rule**: keep where `is_safe=true AND age_score >= MIN_AGE_SCORE (default 3)`
- **System prompt**: flag graphic violence, death details, sexual content; keep natural disasters (factual), science, sports; age_score 5 = "a curious 12-year-old would love this"
- Calls `llm_provider.complete(..., tools=[rate_articles_schema])`

### Step 3 — Brief Generator (`brief_generator.py`)
- Single `llm_provider.complete()` call with article titles+snippets
- System prompt: "FK Grade 6–8, friendly not condescending, analogies to school/sports/games"
- Returns `BriefOutput(markdown_text, audio_script, word_of_day, think_about_it)`
- `audio_script` = markdown stripped to flowing prose for TTS

---

## Environment Variables

```bash
# ── LLM Provider ──────────────────────────────────────────────
LLM_PROVIDER=anthropic          # anthropic | openai | minimax
LLM_MODEL=claude-sonnet-4-6     # model name for the chosen provider
                                # anthropic: claude-sonnet-4-6, claude-haiku-4-5-20251001
                                # openai:    gpt-4o, gpt-4o-mini
                                # minimax:   MiniMax-Text-01, abab6.5s-chat

# Only the key for your chosen provider is required:
ANTHROPIC_API_KEY=sk-ant-...
OPENAI_API_KEY=sk-...
MINIMAX_API_KEY=...

# ── News ──────────────────────────────────────────────────────
NEWSAPI_KEY=...

# ── Email ─────────────────────────────────────────────────────
RESEND_API_KEY=re_...
FROM_EMAIL=brief@kidsnews.app

# ── Database & Storage ────────────────────────────────────────
DATABASE_PATH=./kidsnews.db
AUDIO_DIR=./audio

# ── Pipeline Config ───────────────────────────────────────────
ARTICLES_PER_TOPIC=5        # fetched per topic
MIN_AGE_SCORE=3             # 1-5 threshold
MAX_ARTICLES_IN_BRIEF=6
TTS_VOICE=nova              # alloy|echo|nova|shimmer|fable|onyx
PIPELINE_HOUR=6             # UTC

# ── App ───────────────────────────────────────────────────────
SECRET_KEY=...              # Flask sessions
```

---

## Implementation Phases

### Phase 1 — MVP (4 days)

**Day 1: Foundation**
- `schema.sql` + `init_db.py` + `seed_demo.py`
- `config.py` + `db.py` + `models.py`
- Verify: `python scripts/init_db.py && sqlite3 kidsnews.db ".tables"`

**Day 2: News + Editorial**
- `kidsnews/llm/base.py` — `LLMProvider` ABC + `LLMResponse` dataclass
- `kidsnews/llm/anthropic.py`, `openai.py`, `minimax.py` — provider adapters
- `kidsnews/llm/__init__.py` — `get_llm_provider()` factory
- `news_fetcher.py` with TOPIC_QUERIES mapping + NewsAPI caching
- `editorial.py` using `llm_provider.complete(..., tools=[...])` — provider-agnostic
- `tests/fixtures/sample_articles.json` + `tests/test_editorial.py`

**Day 3: Brief + Podcast + Email**
- `brief_generator.py` → `BriefOutput` dataclass
- `podcast_generator.py` → chunk text (4096 char limit) → MP3
- `email_brief.html` (inline CSS, topic color badges, podcast button)
- `email_sender.py` via Resend

**Day 4: Runner + Scheduler + API**
- `runner.py` — wires steps, try/except per stage, updates delivery status
- `scheduler.py` — APScheduler cron
- `scripts/run_pipeline_once.py --child-id 1`
- Flask API: `/register`, `/login`, `/children` CRUD, `/children/<id>/test-send`

### Phase 2 — Enhancements (post-MVP)
1. S3/Cloudflare R2 for audio hosting (real podcast URLs in email)
2. Timezone-aware scheduling (per child)
3. Flesch-Kincaid grade check → re-prompt Claude if > Grade 9
4. Deduplication across last 3 deliveries
5. Parent preview mode (hold delivery 2h for approval)
6. React/Tailwind parent web UI

---

## Cost Estimate (per child per day)

| Step | Cost |
|---|---|
| LLM editorial rating (20 articles) | ~$0.022 (claude-sonnet-4-6) / ~$0.005 (gpt-4o-mini) |
| LLM brief generation | ~$0.016 (claude-sonnet-4-6) / ~$0.004 (gpt-4o-mini) |
| OpenAI TTS (~1,200 words) | ~$0.012 |
| NewsAPI / Resend | $0.000 (free tiers) |
| **Total** | **~$0.05** |

100 children = ~$5/day.

---

## Deployment

### Recommended: Render (PaaS, simplest path)

Render supports persistent disks, background workers, and git-based deploys. No Docker required for MVP.

**Services to create on Render:**

| Service | Type | Config |
|---|---|---|
| `kidsnews-api` | Web Service | `gunicorn kidsnews.api.app:app` |
| `kidsnews-scheduler` | Background Worker | `python kidsnews/scheduler.py` |

**Audio storage:** Local disk works for development, but Render's ephemeral filesystem loses files on redeploy. For production, use **Cloudflare R2** (S3-compatible, free 10 GB/month) and store a public HTTPS URL in `deliveries.audio_file_path`. Update `storage.py` to upload to R2 on deploy.

**Step-by-step Render deployment:**

```bash
# 1. Push project to GitHub
git init && git add . && git commit -m "initial commit"
gh repo create kidsnews --private && git push -u origin main

# 2. Create a Render account at render.com
#    Connect your GitHub repo

# 3. Create Web Service (Flask API)
#    Build Command:  pip install -r requirements.txt && python scripts/init_db.py
#    Start Command:  gunicorn kidsnews.api.app:app --bind 0.0.0.0:$PORT
#    Add a Disk:     mount path /data, size 1 GB
#    Set env var:    DATABASE_PATH=/data/kidsnews.db
#                    AUDIO_DIR=/data/audio

# 4. Create Background Worker (scheduler)
#    Start Command:  python kidsnews/scheduler.py
#    Same env vars as the web service

# 5. Set all env vars in Render dashboard (same as .env)

# 6. Trigger manual deploy → watch logs for "Scheduler started"
```

**Estimated Render cost:** ~$7/month (Starter web + Starter worker + 1 GB disk).

---

### Alternative: Railway

Nearly identical to Render. Railway auto-detects Python, and each `Procfile` entry becomes a service.

```
# Procfile
web: gunicorn kidsnews.api.app:app --bind 0.0.0.0:$PORT
worker: python kidsnews/scheduler.py
```

```bash
npm install -g @railway/cli
railway login
railway init
railway up
railway variables set LLM_PROVIDER=anthropic ANTHROPIC_API_KEY=sk-ant-... # etc.
```

Railway provides a free PostgreSQL addon — worth switching from SQLite when using Railway to avoid disk persistence issues.

---

### Alternative: VPS (DigitalOcean Droplet / Hetzner)

Most control. Recommended if you want to self-host audio files cheaply.

```bash
# 1. Create a $6/month Ubuntu 22.04 Droplet

# 2. SSH in and install deps
apt update && apt install -y python3.12 python3-pip nginx certbot

# 3. Clone repo and install
git clone https://github.com/you/kidsnews.git /opt/kidsnews
cd /opt/kidsnews && pip install -r requirements.txt
python scripts/init_db.py

# 4. Create systemd service for the scheduler
cat > /etc/systemd/system/kidsnews-scheduler.service << EOF
[Unit]
Description=KidsNews Daily Scheduler
After=network.target

[Service]
WorkingDirectory=/opt/kidsnews
EnvironmentFile=/opt/kidsnews/.env
ExecStart=/usr/bin/python3 kidsnews/scheduler.py
Restart=always

[Install]
WantedBy=multi-user.target
EOF

systemctl enable kidsnews-scheduler && systemctl start kidsnews-scheduler

# 5. Run Flask API via gunicorn + nginx
pip install gunicorn
cat > /etc/systemd/system/kidsnews-api.service << EOF
[Unit]
Description=KidsNews Flask API

[Service]
WorkingDirectory=/opt/kidsnews
EnvironmentFile=/opt/kidsnews/.env
ExecStart=gunicorn kidsnews.api.app:app --bind 127.0.0.1:8000
Restart=always
EOF

systemctl enable kidsnews-api && systemctl start kidsnews-api

# 6. Configure nginx reverse proxy + HTTPS via certbot
#    Point your domain to the Droplet IP, then:
certbot --nginx -d kidsnews.yourdomain.com
```

Audio files live in `/opt/kidsnews/audio/` and are served by nginx at `https://kidsnews.yourdomain.com/audio/<file>`.

---

### Deployment Options Comparison

| | Render | Railway | VPS (DO) |
|---|---|---|---|
| Difficulty | Easy | Easy | Medium |
| Cost/month | ~$7 | ~$5 | ~$6 |
| SQLite support | Disk addon | Use PostgreSQL | Native |
| Audio hosting | Need R2 | Need R2 | nginx static |
| Custom domain | Yes | Yes | Yes |
| Best for | Quick launch | Quick launch | Full control |

---

## Test Plan (Per Milestone)

### Milestone 1 — Foundation (Day 1)

**Goal:** Database initialises cleanly; config loads; models round-trip correctly.

**Unit tests** (`tests/test_foundation.py`):

| Test | What to assert |
|---|---|
| `test_settings_loads_from_env` | Mock `.env`; assert `settings.llm_provider == "anthropic"` |
| `test_settings_missing_key_raises` | Omit `NEWSAPI_KEY`; assert `ValueError` |
| `test_db_init_creates_all_tables` | Run `init_db.py` on a temp DB; query `sqlite_master` for all 8 expected table names |
| `test_topics_seeded` | After init, assert 8 rows in `topics` with correct slugs |
| `test_child_dataclass_with_topics` | Instantiate `Child`; assert `topics` field is a list |

**Manual verification:**
```bash
python scripts/init_db.py
python scripts/seed_demo.py
sqlite3 kidsnews.db ".tables"
# expected: children child_topics deliveries delivery_articles
#           editorial_ratings parents raw_articles topics
sqlite3 kidsnews.db "SELECT name, age, delivery_email FROM children;"
# expected: one row with the demo child
```

**Pass criteria:**
- [ ] All 8 tables exist after `init_db.py`
- [ ] Topics table has 8 rows
- [ ] Demo child has 2+ topics in `child_topics`
- [ ] All unit tests pass (`pytest tests/test_foundation.py -v`)

---

### Milestone 2 — News Fetcher + LLM Editorial Engine (Day 2)

**Goal:** Articles fetched and cached; LLM provider abstraction works across all three adapters; unsafe articles are filtered out.

**Unit tests** (`tests/test_news_fetcher.py`, `tests/test_llm.py`, `tests/test_editorial.py`):

| Test | What to mock | What to assert |
|---|---|---|
| `test_fetcher_maps_topic_to_query` | None | `TOPIC_QUERIES["space"]` contains "NASA" or "rocket" |
| `test_fetcher_deduplicates_by_url` | `requests.get` returning 2 articles with same URL | Only 1 row inserted into `raw_articles` |
| `test_fetcher_skips_cached_articles` | `requests.get` (first call), then DB already has the article | Second call makes 0 DB inserts |
| `test_fetcher_returns_raw_articles` | `requests.get` → `sample_articles.json` | Returns `List[RawArticle]` with correct fields |
| `test_anthropic_adapter_parses_tool_use` | Mock `anthropic.messages.create` returning a `tool_use` block | `LLMResponse.tool_calls[0]["ratings"]` is a list |
| `test_openai_adapter_parses_tool_calls` | Mock `openai.chat.completions.create` returning `tool_calls` | Same structure as above |
| `test_minimax_adapter_uses_custom_base_url` | Mock `openai.OpenAI.__init__` | Called with `base_url` containing `minimaxi.chat` |
| `test_editorial_filters_unsafe` | LLM returns `is_safe=false` for 3 of 10 articles | `rate_and_select()` returns only 7 articles |
| `test_editorial_filters_low_score` | LLM returns `age_score=2` (below threshold 3) | Article excluded from result |
| `test_editorial_respects_max_articles` | 10 safe articles, `max_articles=6` | Returns exactly 6 (highest age_score first) |
| `test_editorial_handles_empty_response` | LLM returns 0 approved articles | Returns `[]`, no exception |

**Fixture file** (`tests/fixtures/sample_articles.json`): 20 articles — mix of clearly safe (science, animals, sports wins), borderline (natural disaster, political conflict), and clearly unsafe (graphic crime, adult content). Annotate with expected `is_safe` and `age_score` for assertion.

**Integration test** (requires real API keys, ~$0.01):
```bash
# Fetch 5 real articles for "space" and rate them
python -c "
from kidsnews.pipeline.news_fetcher import NewsFetcher
from kidsnews.pipeline.editorial import EditorialEngine
articles = NewsFetcher().fetch(['space'], '2026-02-23')
print(f'Fetched: {len(articles)} articles')
approved = EditorialEngine().rate_and_select(articles, child_age=12)
print(f'Approved: {len(approved)} articles')
for a in approved:
    print(f'  [{a.age_score}] {a.simplified_headline}')
"
```

**Pass criteria:**
- [ ] All unit tests pass
- [ ] Integration test fetches ≥3 articles and rates them without error
- [ ] DB `raw_articles` table grows after fetch; second fetch on same date adds 0 rows
- [ ] Switching `LLM_PROVIDER=openai` in `.env` and re-running returns same structure

---

### Milestone 3 — Brief Generator + Podcast + Email (Day 3)

**Goal:** A complete brief is written; audio file is generated; email renders correctly and is deliverable.

**Unit tests** (`tests/test_brief_generator.py`, `tests/test_podcast.py`, `tests/test_email_sender.py`):

| Test | What to mock | What to assert |
|---|---|---|
| `test_brief_prompt_contains_child_name` | Capture `llm_provider.complete` args | System prompt contains child's name |
| `test_brief_prompt_contains_article_titles` | Capture args | User message contains all article titles |
| `test_brief_output_has_all_fields` | Mock LLM returning structured markdown | `BriefOutput.word_of_day` and `.think_about_it` are non-empty strings |
| `test_brief_audio_script_has_no_markdown` | Mock LLM | `audio_script` contains no `#`, `**`, `-` characters |
| `test_brief_estimated_read_time_range` | Mock LLM returning ~1200 word response | `estimated_read_minutes` between 4.0 and 10.0 |
| `test_podcast_chunks_long_text` | None | Text of 10,000 chars is split into chunks ≤4096 chars, each ending at a paragraph boundary |
| `test_podcast_saves_mp3_file` | Mock `openai.audio.speech.create` returning `b"fake-audio"` | File exists at expected path, contains the bytes |
| `test_podcast_concatenates_chunks` | Mock TTS returning different bytes per chunk | Output file = concatenation of all chunks |
| `test_email_html_contains_child_name` | None (pure rendering) | Rendered HTML contains child's name |
| `test_email_html_contains_podcast_button` | None | HTML contains an `<a>` tag with "Listen" or "Podcast" text |
| `test_email_topic_badges_correct_colors` | None | "science" badge uses `#2563EB` |
| `test_email_sender_calls_resend` | Mock `resend.Emails.send` | Called with correct `to`, `from`, `subject` fields |
| `test_email_sender_returns_message_id` | Mock returning `{"id": "abc123"}` | Returns `"abc123"` |

**Integration tests** (requires real API keys, ~$0.03):
```bash
# Generate a real brief from fixture articles
python -c "
from kidsnews.pipeline.brief_generator import BriefGenerator
from kidsnews.database.models import Child
import json, pathlib

articles = json.loads(pathlib.Path('tests/fixtures/sample_articles.json').read_text())[:6]
child = Child(id=1, parent_id=1, name='Alex', age=12,
              delivery_email='test@example.com', timezone='UTC', topics=['science','space'])
brief = BriefGenerator().generate(articles, child, '2026-02-23')
print(brief.markdown_text[:500])
print('---')
print('Word of day:', brief.word_of_day)
print('Think about it:', brief.think_about_it)
"

# Generate a real MP3 (30-second test)
python -c "
from kidsnews.pipeline.podcast_generator import PodcastGenerator
path = PodcastGenerator().generate('Hello Alex! Today in science, researchers discovered...', 1, '2026-02-23')
print('Audio saved to:', path)
import os; print('File size:', os.path.getsize(path), 'bytes')
"
```

**Email render check:**
```bash
# Save rendered HTML to file, open in browser
python -c "
from kidsnews.pipeline.email_sender import EmailSender
# ... render only, don't send
" > /tmp/test_email.html
open /tmp/test_email.html   # macOS
```

**Pass criteria:**
- [ ] All unit tests pass
- [ ] Brief contains all 5 required sections (Top Story, In The News, Corner, Word of Day, Think About It)
- [ ] `audio_script` field has no markdown formatting characters
- [ ] MP3 file is > 50 KB and plays correctly
- [ ] Email HTML renders without broken layout in a browser
- [ ] Test email received at a real inbox (check spam folder too)

---

### Milestone 4 — Runner, Scheduler, Flask API (Day 4)

**Goal:** Full pipeline runs end-to-end for one child; scheduler triggers it daily; API allows parent to manage profiles and trigger test sends.

**Unit tests** (`tests/test_runner.py`, `tests/test_api.py`):

| Test | What to mock | What to assert |
|---|---|---|
| `test_runner_creates_delivery_record` | All pipeline steps | `deliveries` table has a new row with `status=sent` |
| `test_runner_marks_failed_on_fetch_error` | `NewsFetcher.fetch` raises `Exception` | Delivery row has `status=failed`, `error_message` is set |
| `test_runner_skips_when_too_few_articles` | Editorial returns `[]` | Delivery has `status=skipped`, no TTS or email called |
| `test_runner_prevents_duplicate_delivery` | Run twice for same child + date | Second run returns existing delivery, no duplicate DB row |
| `test_runner_logs_all_article_ids` | All steps succeed | `delivery_articles` table has rows linking delivery to articles |
| `test_api_register_creates_parent` | None (uses test DB) | `POST /register` returns 201; parent row in DB |
| `test_api_login_returns_session` | None | `POST /login` with correct credentials returns 200 + session cookie |
| `test_api_login_rejects_wrong_password` | None | Returns 401 |
| `test_api_create_child_requires_auth` | None | `POST /children` without session returns 401 |
| `test_api_create_child_saves_topics` | None | After `POST /children` with topics, `child_topics` table has rows |
| `test_api_test_send_triggers_pipeline` | `PipelineRunner.run_for_child` | Called with correct `child_id`; returns 202 |
| `test_api_test_send_wrong_parent` | None | Parent A cannot trigger test send for Parent B's child (403) |

**End-to-end integration test:**
```bash
# Full pipeline for demo child (real APIs, ~$0.05)
python scripts/run_pipeline_once.py --child-id 1

# Inspect results
sqlite3 kidsnews.db "
  SELECT d.status, d.completed_at, d.email_message_id,
         count(da.raw_article_id) as article_count
  FROM deliveries d
  LEFT JOIN delivery_articles da ON da.delivery_id = d.id
  WHERE d.child_id = 1
  GROUP BY d.id
  ORDER BY d.id DESC LIMIT 1;
"

ls -lh audio/   # confirm MP3 exists
```

**Scheduler smoke test:**
```bash
# Temporarily set PIPELINE_HOUR to current UTC hour + 1 minute from now
# Watch logs
python kidsnews/scheduler.py &
sleep 65
# Confirm "Running daily pipeline" appears in logs
kill %1
```

**API smoke test:**
```bash
# Start the API
flask --app kidsnews.api.app run --port 5000 &

# Register a parent
curl -s -X POST http://localhost:5000/register \
  -H "Content-Type: application/json" \
  -d '{"email":"parent@test.com","password":"test123","full_name":"Test Parent"}' | jq .

# Login
curl -s -c cookies.txt -X POST http://localhost:5000/login \
  -H "Content-Type: application/json" \
  -d '{"email":"parent@test.com","password":"test123"}' | jq .

# Create a child
curl -s -b cookies.txt -X POST http://localhost:5000/children \
  -H "Content-Type: application/json" \
  -d '{"name":"Sam","age":11,"delivery_email":"sam@test.com","topics":["science","space"]}' | jq .

# Trigger test send
curl -s -b cookies.txt -X POST http://localhost:5000/children/1/test-send | jq .

kill %1
```

**Pass criteria:**
- [ ] All unit tests pass (`pytest tests/ -v`)
- [ ] `run_pipeline_once.py` exits with `status=sent`
- [ ] Delivery record in DB has `completed_at` timestamp and `email_message_id`
- [ ] MP3 file present for the delivery
- [ ] Email received in inbox
- [ ] API register → login → create child → test-send flow works end-to-end
- [ ] Re-running `run_pipeline_once.py` for the same child + date does not create a duplicate delivery

---

### Full End-to-End Checklist (after all 4 milestones)

```bash
pytest tests/ -v --tb=short          # all unit tests green
python scripts/run_pipeline_once.py --child-id 1   # integration pass
```

- [ ] All unit tests pass
- [ ] `raw_articles` table has new rows after fetch
- [ ] `editorial_ratings` shows both approved and filtered articles
- [ ] `deliveries` row has `status=sent`
- [ ] `audio/1_{date}.mp3` exists, > 100 KB, plays correctly
- [ ] Email received; renders correctly on mobile (Gmail + Apple Mail)
- [ ] Switching `LLM_PROVIDER` between `anthropic` and `openai` and re-running produces a valid brief from both
