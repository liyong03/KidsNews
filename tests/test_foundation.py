"""
Milestone 1 — Foundation tests.
All tests use a temporary SQLite database and a controlled environment;
no real API keys are required.
"""
import os
import sqlite3
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest


# ─────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────

REQUIRED_TABLES = {
    "parents",
    "topics",
    "children",
    "child_topics",
    "raw_articles",
    "editorial_ratings",
    "deliveries",
    "delivery_articles",
}

EXPECTED_TOPIC_SLUGS = {
    "space", "animals", "science", "technology", "environment",
    "history", "sports", "arts", "world", "health", "inventions", "oceans",
}

VALID_ENV = {
    "LLM_PROVIDER": "anthropic",
    "LLM_MODEL": "claude-sonnet-4-6",
    "ANTHROPIC_API_KEY": "sk-ant-test",
    "NEWSAPI_KEY": "newsapi-test",
    "RESEND_API_KEY": "re_test",
}


def _get_tables(db_path: str) -> set[str]:
    conn = sqlite3.connect(db_path)
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    conn.close()
    return {r[0] for r in rows}


# ─────────────────────────────────────────────────────────────
# Config tests
# ─────────────────────────────────────────────────────────────

class TestSettings:
    """
    Each test calls load_settings() directly with a patched environment.
    No module reloading needed — load_settings() reads os.environ fresh each call.
    """

    def test_loads_from_env(self):
        from kidsnews.config import load_settings
        with patch.dict(os.environ, VALID_ENV, clear=True):
            s = load_settings()
        assert s.llm_provider == "anthropic"
        assert s.llm_model == "claude-sonnet-4-6"
        assert s.articles_per_topic == 15
        assert s.min_age_score == 3
        assert s.max_articles_in_brief == 6
        assert s.pipeline_hour == 6

    def test_defaults_applied_when_optional_vars_absent(self):
        from kidsnews.config import load_settings
        with patch.dict(os.environ, VALID_ENV, clear=True):
            s = load_settings()
        assert s.from_email == "brief@kidsnews.app"
        assert s.tts_voice == "nova"
        assert s.database_path == "./kidsnews.db"

    def test_missing_newsapi_key_raises(self):
        from kidsnews.config import load_settings
        env = {k: v for k, v in VALID_ENV.items() if k != "NEWSAPI_KEY"}
        with patch.dict(os.environ, env, clear=True):
            with pytest.raises(ValueError, match="NEWSAPI_KEY"):
                load_settings()

    def test_missing_resend_key_raises(self):
        from kidsnews.config import load_settings
        env = {k: v for k, v in VALID_ENV.items() if k != "RESEND_API_KEY"}
        with patch.dict(os.environ, env, clear=True):
            with pytest.raises(ValueError, match="RESEND_API_KEY"):
                load_settings()

    def test_missing_provider_api_key_does_not_raise_at_load_time(self):
        # LLM API key validation is deferred to the provider factory (Day 2),
        # so init_db and other non-LLM scripts can run without it.
        from kidsnews.config import load_settings
        env = {k: v for k, v in VALID_ENV.items() if k != "ANTHROPIC_API_KEY"}
        with patch.dict(os.environ, env, clear=True):
            s = load_settings()  # must not raise
        assert s.anthropic_api_key == ""

    def test_invalid_llm_provider_raises(self):
        from kidsnews.config import load_settings
        with patch.dict(os.environ, {**VALID_ENV, "LLM_PROVIDER": "grok"}, clear=True):
            with pytest.raises(ValueError, match="LLM_PROVIDER"):
                load_settings()

    def test_all_three_providers_accepted(self):
        from kidsnews.config import load_settings
        for provider, key in [
            ("anthropic", "ANTHROPIC_API_KEY"),
            ("openai",    "OPENAI_API_KEY"),
            ("minimax",   "MINIMAX_API_KEY"),
        ]:
            env = {
                "LLM_PROVIDER": provider,
                key: "test-key",
                "NEWSAPI_KEY": "newsapi-test",
                "RESEND_API_KEY": "re_test",
            }
            with patch.dict(os.environ, env, clear=True):
                s = load_settings()
            assert s.llm_provider == provider


# ─────────────────────────────────────────────────────────────
# Database initialisation tests
# ─────────────────────────────────────────────────────────────

class TestDatabaseInit:

    def test_creates_all_tables(self):
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
            db_path = f.name
        try:
            from kidsnews.database.db import init_db
            init_db(db_path)
            tables = _get_tables(db_path)
            assert REQUIRED_TABLES == tables
        finally:
            os.unlink(db_path)

    def test_topics_seeded_with_correct_slugs(self):
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
            db_path = f.name
        try:
            from kidsnews.database.db import init_db
            init_db(db_path)
            conn = sqlite3.connect(db_path)
            rows = conn.execute("SELECT slug FROM topics").fetchall()
            conn.close()
            slugs = {r[0] for r in rows}
            assert slugs == EXPECTED_TOPIC_SLUGS
        finally:
            os.unlink(db_path)

    def test_topics_seeded_count(self):
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
            db_path = f.name
        try:
            from kidsnews.database.db import init_db
            init_db(db_path)
            conn = sqlite3.connect(db_path)
            count = conn.execute("SELECT COUNT(*) FROM topics").fetchone()[0]
            conn.close()
            assert count == 12
        finally:
            os.unlink(db_path)

    def test_init_is_idempotent(self):
        """Running init_db twice must not raise or duplicate topics."""
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
            db_path = f.name
        try:
            from kidsnews.database.db import init_db
            init_db(db_path)
            init_db(db_path)  # second run
            conn = sqlite3.connect(db_path)
            count = conn.execute("SELECT COUNT(*) FROM topics").fetchone()[0]
            conn.close()
            assert count == 12  # still 12, not 24
        finally:
            os.unlink(db_path)

    def test_foreign_keys_enforced(self):
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
            db_path = f.name
        try:
            from kidsnews.database.db import init_db
            init_db(db_path)
            conn = sqlite3.connect(db_path)
            conn.execute("PRAGMA foreign_keys = ON")
            with pytest.raises(sqlite3.IntegrityError):
                # child_topics references a non-existent child_id
                conn.execute(
                    "INSERT INTO child_topics (child_id, topic_id) VALUES (999, 1)"
                )
            conn.close()
        finally:
            os.unlink(db_path)

    def test_deliveries_unique_constraint(self):
        """Cannot insert two deliveries for the same child on the same date."""
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
            db_path = f.name
        try:
            from kidsnews.database.db import init_db
            init_db(db_path)
            conn = sqlite3.connect(db_path)
            conn.execute("PRAGMA foreign_keys = OFF")  # bypass FK for this test
            conn.execute(
                "INSERT INTO deliveries (child_id, delivery_date, status) VALUES (1, '2026-02-23', 'pending')"
            )
            conn.commit()
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO deliveries (child_id, delivery_date, status) VALUES (1, '2026-02-23', 'sent')"
                )
            conn.close()
        finally:
            os.unlink(db_path)

    def test_deliveries_status_check_constraint(self):
        """Status must be one of the allowed values."""
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
            db_path = f.name
        try:
            from kidsnews.database.db import init_db
            init_db(db_path)
            conn = sqlite3.connect(db_path)
            conn.execute("PRAGMA foreign_keys = OFF")
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO deliveries (child_id, delivery_date, status) VALUES (1, '2026-02-23', 'invalid')"
                )
            conn.close()
        finally:
            os.unlink(db_path)


# ─────────────────────────────────────────────────────────────
# get_db context manager tests
# ─────────────────────────────────────────────────────────────

class TestGetDb:

    def test_commits_on_success(self):
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
            db_path = f.name
        try:
            from kidsnews.database.db import init_db, get_db
            init_db(db_path)
            with get_db(db_path) as conn:
                conn.execute("PRAGMA foreign_keys = OFF")
                conn.execute(
                    "INSERT INTO deliveries (child_id, delivery_date, status) VALUES (1, '2026-02-23', 'pending')"
                )
            # Re-open and verify the row persisted
            verify = sqlite3.connect(db_path)
            row = verify.execute("SELECT status FROM deliveries WHERE delivery_date='2026-02-23'").fetchone()
            verify.close()
            assert row is not None
            assert row[0] == "pending"
        finally:
            os.unlink(db_path)

    def test_rolls_back_on_exception(self):
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
            db_path = f.name
        try:
            from kidsnews.database.db import init_db, get_db
            init_db(db_path)
            with pytest.raises(RuntimeError):
                with get_db(db_path) as conn:
                    conn.execute("PRAGMA foreign_keys = OFF")
                    conn.execute(
                        "INSERT INTO deliveries (child_id, delivery_date, status) VALUES (1, '2026-02-23', 'pending')"
                    )
                    raise RuntimeError("simulated failure")
            verify = sqlite3.connect(db_path)
            row = verify.execute("SELECT COUNT(*) FROM deliveries").fetchone()
            verify.close()
            assert row[0] == 0  # rolled back
        finally:
            os.unlink(db_path)


# ─────────────────────────────────────────────────────────────
# Models tests
# ─────────────────────────────────────────────────────────────

class TestModels:

    def test_child_dataclass_defaults(self):
        from kidsnews.database.models import Child
        child = Child(
            id=1, parent_id=1, name="Alex", age=12,
            delivery_email="alex@demo.com"
        )
        assert child.timezone == "America/New_York"
        assert child.is_active is True
        assert child.topics == []

    def test_child_dataclass_with_topics(self):
        from kidsnews.database.models import Child
        child = Child(
            id=1, parent_id=1, name="Sam", age=11,
            delivery_email="sam@demo.com",
            topics=["science", "space"]
        )
        assert len(child.topics) == 2
        assert "science" in child.topics

    def test_delivery_defaults(self):
        from kidsnews.database.models import Delivery
        d = Delivery(child_id=1, delivery_date="2026-02-23")
        assert d.status == "pending"
        assert d.id is None
        assert d.brief_text is None

    def test_raw_article_fields(self):
        from kidsnews.database.models import RawArticle
        article = RawArticle(
            id=1,
            news_api_id="abc123",
            topic_slug="space",
            title="NASA Discovers New Planet",
            url="https://example.com/nasa",
            source_name="NASA News",
        )
        assert article.topic_slug == "space"
        assert article.content_snippet == ""

    def test_editorial_rating_fields(self):
        from kidsnews.database.models import EditorialRating
        rating = EditorialRating(raw_article_id=5, is_safe=True, age_score=4)
        assert rating.flag_reason is None
        assert rating.simplified_headline == ""


# ─────────────────────────────────────────────────────────────
# Seed script tests
# ─────────────────────────────────────────────────────────────

class TestSeedDemo:

    def _run_seed(self, db_path: str) -> None:
        from kidsnews.database.db import init_db, get_db
        import bcrypt
        init_db(db_path)
        password_hash = bcrypt.hashpw(b"demo1234", bcrypt.gensalt()).decode()
        with get_db(db_path) as conn:
            cursor = conn.execute(
                "INSERT INTO parents (email, password_hash, full_name) VALUES (?, ?, ?)",
                ("parent@demo.com", password_hash, "Demo Parent"),
            )
            parent_id = cursor.lastrowid
            cursor = conn.execute(
                "INSERT INTO children (parent_id, name, age, delivery_email, timezone) VALUES (?, ?, ?, ?, ?)",
                (parent_id, "Alex", 12, "alex@demo.com", "America/New_York"),
            )
            child_id = cursor.lastrowid
            for slug in ["science", "space"]:
                topic = conn.execute("SELECT id FROM topics WHERE slug=?", (slug,)).fetchone()
                if topic:
                    conn.execute(
                        "INSERT OR IGNORE INTO child_topics (child_id, topic_id) VALUES (?, ?)",
                        (child_id, topic[0]),
                    )

    def test_seed_creates_parent(self):
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
            db_path = f.name
        try:
            self._run_seed(db_path)
            conn = sqlite3.connect(db_path)
            row = conn.execute("SELECT email, full_name FROM parents").fetchone()
            conn.close()
            assert row[0] == "parent@demo.com"
            assert row[1] == "Demo Parent"
        finally:
            os.unlink(db_path)

    def test_seed_creates_child_with_correct_age(self):
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
            db_path = f.name
        try:
            self._run_seed(db_path)
            conn = sqlite3.connect(db_path)
            row = conn.execute("SELECT name, age FROM children").fetchone()
            conn.close()
            assert row[0] == "Alex"
            assert row[1] == 12
        finally:
            os.unlink(db_path)

    def test_seed_creates_child_topics(self):
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
            db_path = f.name
        try:
            self._run_seed(db_path)
            conn = sqlite3.connect(db_path)
            count = conn.execute("SELECT COUNT(*) FROM child_topics").fetchone()[0]
            conn.close()
            assert count == 2
        finally:
            os.unlink(db_path)

    def test_seed_password_is_hashed(self):
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
            db_path = f.name
        try:
            self._run_seed(db_path)
            import bcrypt
            conn = sqlite3.connect(db_path)
            row = conn.execute("SELECT password_hash FROM parents").fetchone()
            conn.close()
            stored = row[0].encode()
            assert bcrypt.checkpw(b"demo1234", stored)
            assert row[0] != "demo1234"  # never stored in plain text
        finally:
            os.unlink(db_path)
