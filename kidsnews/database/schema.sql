PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

-- ─────────────────────────────────────────────
-- Parents (account holders)
-- ─────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS parents (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    email         TEXT    NOT NULL UNIQUE,
    password_hash TEXT    NOT NULL,
    full_name     TEXT    NOT NULL,
    created_at    TEXT    NOT NULL DEFAULT (datetime('now')),
    is_active     INTEGER NOT NULL DEFAULT 1
);

-- ─────────────────────────────────────────────
-- Topics (lookup table, seeded at init)
-- ─────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS topics (
    id    INTEGER PRIMARY KEY AUTOINCREMENT,
    slug  TEXT    NOT NULL UNIQUE,
    label TEXT    NOT NULL
);

-- ─────────────────────────────────────────────
-- Children
-- ─────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS children (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    parent_id      INTEGER NOT NULL REFERENCES parents(id) ON DELETE CASCADE,
    name           TEXT    NOT NULL,
    age            INTEGER NOT NULL CHECK(age BETWEEN 6 AND 14),
    delivery_email TEXT    NOT NULL,
    timezone       TEXT    NOT NULL DEFAULT 'America/New_York',
    password_hash  TEXT,
    is_active      INTEGER NOT NULL DEFAULT 1,
    created_at     TEXT    NOT NULL DEFAULT (datetime('now'))
);

-- ─────────────────────────────────────────────
-- Child <-> Topic many-to-many
-- ─────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS child_topics (
    child_id  INTEGER NOT NULL REFERENCES children(id) ON DELETE CASCADE,
    topic_id  INTEGER NOT NULL REFERENCES topics(id)   ON DELETE CASCADE,
    PRIMARY KEY (child_id, topic_id)
);

-- ─────────────────────────────────────────────
-- Cached raw articles
-- ─────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS raw_articles (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    news_api_id     TEXT    NOT NULL UNIQUE,
    topic_slug      TEXT    NOT NULL,
    title           TEXT    NOT NULL,
    source_name     TEXT,
    url             TEXT    NOT NULL,
    published_at    TEXT,
    content_snippet TEXT,
    fetched_at      TEXT    NOT NULL DEFAULT (datetime('now'))
);

-- ─────────────────────────────────────────────
-- Editorial decisions (LLM ratings)
-- ─────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS editorial_ratings (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    raw_article_id      INTEGER NOT NULL REFERENCES raw_articles(id),
    is_safe             INTEGER NOT NULL,
    age_score           INTEGER NOT NULL CHECK(age_score BETWEEN 1 AND 5),
    simplified_headline TEXT,
    flag_reason         TEXT,
    rated_at            TEXT    NOT NULL DEFAULT (datetime('now'))
);

-- ─────────────────────────────────────────────
-- Daily deliveries (one row per child per day)
-- ─────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS deliveries (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    child_id         INTEGER NOT NULL REFERENCES children(id),
    delivery_date    TEXT    NOT NULL,
    status           TEXT    NOT NULL DEFAULT 'pending'
                             CHECK(status IN ('pending','generating','sent','failed','skipped')),
    brief_text       TEXT,
    audio_file_path  TEXT,
    email_message_id TEXT,
    error_message    TEXT,
    started_at       TEXT,
    completed_at     TEXT,
    UNIQUE(child_id, delivery_date)
);

-- ─────────────────────────────────────────────
-- Delivery <-> Article junction
-- ─────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS delivery_articles (
    delivery_id    INTEGER NOT NULL REFERENCES deliveries(id) ON DELETE CASCADE,
    raw_article_id INTEGER NOT NULL REFERENCES raw_articles(id),
    display_order  INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (delivery_id, raw_article_id)
);

-- ─────────────────────────────────────────────
-- Indexes
-- ─────────────────────────────────────────────
CREATE INDEX IF NOT EXISTS idx_deliveries_child_date
    ON deliveries(child_id, delivery_date);

CREATE INDEX IF NOT EXISTS idx_raw_articles_topic_fetched
    ON raw_articles(topic_slug, fetched_at);

CREATE INDEX IF NOT EXISTS idx_children_parent
    ON children(parent_id);
