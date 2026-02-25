"""
Day 4 — PipelineRunner tests.
External API calls (LLM, TTS, email) are all mocked.
Database operations use a real SQLite tmp_db.
"""
from unittest.mock import MagicMock, patch

import pytest

from kidsnews.database.db import get_db
from kidsnews.database.models import EditorialRating, RawArticle
from kidsnews.pipeline.brief_generator import BriefOutput
from kidsnews.pipeline.runner import MIN_APPROVED_ARTICLES, PipelineRunner

DATE = "2026-02-23"


# ─────────────────────────────────────────────────────────────
# Fixtures
# ─────────────────────────────────────────────────────────────

@pytest.fixture
def db_with_child(tmp_db):
    """tmp_db with one parent + one active child. Returns (db_path, child_id)."""
    with get_db(tmp_db) as conn:
        conn.execute(
            "INSERT INTO parents (email, password_hash, full_name) VALUES (?, ?, ?)",
            ("parent@test.com", "hashed", "Test Parent"),
        )
        parent_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.execute(
            "INSERT INTO children (parent_id, name, age, delivery_email) "
            "VALUES (?, ?, ?, ?)",
            (parent_id, "Alex", 12, "alex@test.com"),
        )
        child_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        topic_row = conn.execute(
            "SELECT id FROM topics WHERE slug = 'science'"
        ).fetchone()
        if topic_row:
            conn.execute(
                "INSERT OR IGNORE INTO child_topics (child_id, topic_id) VALUES (?, ?)",
                (child_id, topic_row["id"]),
            )
    return tmp_db, child_id


@pytest.fixture
def db_with_articles(db_with_child):
    """Extends db_with_child: also inserts MIN_APPROVED_ARTICLES raw articles."""
    db_path, child_id = db_with_child
    articles = [
        RawArticle(
            id=i, news_api_id=f"hash{i}", topic_slug="science",
            title=f"Article {i}", url=f"https://example.com/{i}",
            source_name="Test Source",
        )
        for i in range(1, MIN_APPROVED_ARTICLES + 1)
    ]
    with get_db(db_path) as conn:
        conn.executemany(
            "INSERT OR IGNORE INTO raw_articles "
            "(id, news_api_id, topic_slug, title, url, source_name) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            [(a.id, a.news_api_id, a.topic_slug, a.title, a.url, a.source_name)
             for a in articles],
        )
    return db_path, child_id, articles


@pytest.fixture
def sample_ratings(db_with_articles):
    _, _, articles = db_with_articles
    return [
        EditorialRating(raw_article_id=a.id, is_safe=True, age_score=4,
                        simplified_headline=f"Headline {a.id}")
        for a in articles
    ]


@pytest.fixture
def sample_brief():
    return BriefOutput(
        markdown_text="## Good Morning!\n\nToday's top story.",
        audio_script="Good morning! Today's top story is about science.",
        word_of_day="Gravity",
        word_definition="A force that attracts objects toward each other.",
        think_about_it="What would happen if there were no gravity?",
        estimated_read_minutes=6.0,
    )


# ─────────────────────────────────────────────────────────────
# Helpers — mock factory functions
# ─────────────────────────────────────────────────────────────

def _mock_fetcher(articles: list[RawArticle]):
    instance = MagicMock()
    instance.fetch.return_value = articles
    cls = MagicMock(return_value=instance)
    return cls


def _mock_editorial(approved: list[RawArticle], ratings: list[EditorialRating]):
    instance = MagicMock()
    instance.rate_and_select.return_value = (approved, ratings)
    cls = MagicMock(return_value=instance)
    return cls


def _mock_brief_gen(brief: BriefOutput):
    instance = MagicMock()
    instance.generate.return_value = brief
    cls = MagicMock(return_value=instance)
    return cls


def _mock_podcast(path: str = "/tmp/audio/1_2026-02-23.mp3",
                  side_effect=None):
    instance = MagicMock()
    if side_effect:
        instance.generate.side_effect = side_effect
    else:
        instance.generate.return_value = path
    cls = MagicMock(return_value=instance)
    return cls


def _mock_email(message_id: str = "msg-abc-123"):
    instance = MagicMock()
    instance.send.return_value = message_id
    cls = MagicMock(return_value=instance)
    return cls


def _run(db_path, child_id, articles, ratings, brief,
         dry_run=False, podcast_cls=None, email_cls=None):
    """Run the pipeline with all external dependencies mocked."""
    with patch("kidsnews.pipeline.runner.NewsFetcher", _mock_fetcher(articles)), \
         patch("kidsnews.pipeline.runner.get_llm_provider", MagicMock()), \
         patch("kidsnews.pipeline.runner.EditorialEngine", _mock_editorial(articles, ratings)), \
         patch("kidsnews.pipeline.runner.BriefGenerator", _mock_brief_gen(brief)), \
         patch("kidsnews.pipeline.runner.PodcastGenerator", podcast_cls or _mock_podcast()), \
         patch("kidsnews.pipeline.runner.EmailSender", email_cls or _mock_email()):
        runner = PipelineRunner(db_path=db_path, dry_run=dry_run)
        return runner.run_for_child(child_id, DATE)


# ─────────────────────────────────────────────────────────────
# Happy path
# ─────────────────────────────────────────────────────────────

class TestRunForChild:

    def test_happy_path_status_is_sent(self, db_with_articles, sample_ratings, sample_brief):
        db_path, child_id, articles = db_with_articles
        delivery = _run(db_path, child_id, articles, sample_ratings, sample_brief)
        assert delivery.status == "sent"

    def test_brief_text_saved_to_delivery(self, db_with_articles, sample_ratings, sample_brief):
        db_path, child_id, articles = db_with_articles
        delivery = _run(db_path, child_id, articles, sample_ratings, sample_brief)
        assert delivery.brief_text == sample_brief.markdown_text

    def test_audio_file_path_saved(self, db_with_articles, sample_ratings, sample_brief):
        db_path, child_id, articles = db_with_articles
        delivery = _run(db_path, child_id, articles, sample_ratings, sample_brief)
        assert delivery.audio_file_path is not None

    def test_email_message_id_saved(self, db_with_articles, sample_ratings, sample_brief):
        db_path, child_id, articles = db_with_articles
        delivery = _run(db_path, child_id, articles, sample_ratings, sample_brief)
        assert delivery.email_message_id == "msg-abc-123"

    def test_dry_run_does_not_send_email(self, db_with_articles, sample_ratings, sample_brief):
        db_path, child_id, articles = db_with_articles
        email_cls = _mock_email()
        _run(db_path, child_id, articles, sample_ratings, sample_brief,
             dry_run=True, email_cls=email_cls)
        email_cls.return_value.send.assert_not_called()

    def test_dry_run_status_is_not_sent(self, db_with_articles, sample_ratings, sample_brief):
        db_path, child_id, articles = db_with_articles
        delivery = _run(db_path, child_id, articles, sample_ratings, sample_brief,
                        dry_run=True)
        assert delivery.status != "sent"

    def test_podcast_failure_is_non_fatal(self, db_with_articles, sample_ratings, sample_brief):
        """Pipeline completes even when TTS throws an exception."""
        db_path, child_id, articles = db_with_articles
        broken_podcast = _mock_podcast(side_effect=RuntimeError("TTS unavailable"))
        delivery = _run(db_path, child_id, articles, sample_ratings, sample_brief,
                        podcast_cls=broken_podcast)
        assert delivery.status == "sent"
        assert delivery.audio_file_path is None

    def test_skipped_when_too_few_approved_articles(self, db_with_child, sample_brief):
        """When fewer than MIN_APPROVED_ARTICLES are approved, status = 'skipped'."""
        db_path, child_id = db_with_child
        # Insert only MIN_APPROVED_ARTICLES - 1 articles
        few_articles = [
            RawArticle(id=i, news_api_id=f"h{i}", topic_slug="science",
                       title=f"Article {i}", url=f"https://example.com/{i}")
            for i in range(1, MIN_APPROVED_ARTICLES)  # one fewer than minimum
        ]
        few_ratings = [
            EditorialRating(raw_article_id=a.id, is_safe=True, age_score=4)
            for a in few_articles
        ]
        delivery = _run(db_path, child_id, few_articles, few_ratings, sample_brief)
        assert delivery.status == "skipped"

    def test_idempotent_already_sent(self, db_with_articles, sample_ratings, sample_brief):
        """Running the pipeline again for an already-sent delivery is a no-op."""
        db_path, child_id, articles = db_with_articles
        _run(db_path, child_id, articles, sample_ratings, sample_brief)

        # Second run — track how many times NewsFetcher is instantiated
        fetcher_cls = _mock_fetcher(articles)
        with patch("kidsnews.pipeline.runner.NewsFetcher", fetcher_cls), \
             patch("kidsnews.pipeline.runner.get_llm_provider", MagicMock()), \
             patch("kidsnews.pipeline.runner.EditorialEngine", _mock_editorial(articles, sample_ratings)), \
             patch("kidsnews.pipeline.runner.BriefGenerator", _mock_brief_gen(sample_brief)), \
             patch("kidsnews.pipeline.runner.PodcastGenerator", _mock_podcast()), \
             patch("kidsnews.pipeline.runner.EmailSender", _mock_email()):
            runner = PipelineRunner(db_path=db_path)
            delivery = runner.run_for_child(child_id, DATE)

        assert delivery.status == "sent"
        fetcher_cls.assert_not_called()  # not called a second time

    def test_pipeline_error_marks_delivery_failed(self, db_with_child):
        """An unrecoverable error in any step marks the delivery as 'failed'."""
        db_path, child_id = db_with_child
        broken_fetcher = MagicMock()
        broken_fetcher.return_value.fetch.side_effect = RuntimeError("NewsAPI down")

        with patch("kidsnews.pipeline.runner.NewsFetcher", broken_fetcher), \
             patch("kidsnews.pipeline.runner.get_llm_provider", MagicMock()):
            runner = PipelineRunner(db_path=db_path)
            delivery = runner.run_for_child(child_id, DATE)

        assert delivery.status == "failed"
        assert "NewsAPI down" in (delivery.error_message or "")

    def test_unknown_child_raises_value_error(self, tmp_db):
        with pytest.raises(ValueError, match="not found"):
            PipelineRunner(db_path=tmp_db).run_for_child(child_id=9999, date=DATE)


# ─────────────────────────────────────────────────────────────
# run_all_active_children
# ─────────────────────────────────────────────────────────────

class TestRunAllActiveChildren:

    def test_runs_only_for_active_children(self, tmp_db, sample_brief):
        # Insert 2 active + 1 inactive child
        with get_db(tmp_db) as conn:
            conn.execute(
                "INSERT INTO parents (email, password_hash, full_name) VALUES (?, ?, ?)",
                ("p@test.com", "h", "Parent"),
            )
            parent_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
            for i, (name, active) in enumerate(
                [("Alice", 1), ("Bob", 1), ("Charlie", 0)], start=1
            ):
                conn.execute(
                    "INSERT INTO children (parent_id, name, age, delivery_email, is_active) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (parent_id, name, 12, f"child{i}@test.com", active),
                )

        articles = [
            RawArticle(id=i, news_api_id=f"h{i}", topic_slug="science",
                       title=f"A{i}", url=f"https://x.com/{i}")
            for i in range(1, MIN_APPROVED_ARTICLES + 1)
        ]
        ratings = [
            EditorialRating(raw_article_id=a.id, is_safe=True, age_score=4)
            for a in articles
        ]

        # Insert articles into DB so FK constraints pass
        with get_db(tmp_db) as conn:
            conn.executemany(
                "INSERT OR IGNORE INTO raw_articles "
                "(id, news_api_id, topic_slug, title, url) VALUES (?, ?, ?, ?, ?)",
                [(a.id, a.news_api_id, a.topic_slug, a.title, a.url) for a in articles],
            )

        with patch("kidsnews.pipeline.runner.NewsFetcher", _mock_fetcher(articles)), \
             patch("kidsnews.pipeline.runner.get_llm_provider", MagicMock()), \
             patch("kidsnews.pipeline.runner.EditorialEngine", _mock_editorial(articles, ratings)), \
             patch("kidsnews.pipeline.runner.BriefGenerator", _mock_brief_gen(sample_brief)), \
             patch("kidsnews.pipeline.runner.PodcastGenerator", _mock_podcast()), \
             patch("kidsnews.pipeline.runner.EmailSender", _mock_email()):
            runner = PipelineRunner(db_path=tmp_db)
            deliveries = runner.run_all_active_children(DATE)

        assert len(deliveries) == 2  # only Alice and Bob


# ─────────────────────────────────────────────────────────────
# Database persistence
# ─────────────────────────────────────────────────────────────

class TestDeliveryPersistence:

    def test_delivery_row_written_to_db(self, db_with_articles, sample_ratings, sample_brief):
        db_path, child_id, articles = db_with_articles
        _run(db_path, child_id, articles, sample_ratings, sample_brief)

        with get_db(db_path) as conn:
            row = conn.execute(
                "SELECT status FROM deliveries WHERE child_id = ? AND delivery_date = ?",
                (child_id, DATE),
            ).fetchone()
        assert row is not None
        assert row["status"] == "sent"

    def test_editorial_ratings_saved(self, db_with_articles, sample_ratings, sample_brief):
        db_path, child_id, articles = db_with_articles
        _run(db_path, child_id, articles, sample_ratings, sample_brief)

        with get_db(db_path) as conn:
            count = conn.execute(
                "SELECT COUNT(*) FROM editorial_ratings"
            ).fetchone()[0]
        assert count == len(sample_ratings)

    def test_delivery_articles_saved(self, db_with_articles, sample_ratings, sample_brief):
        db_path, child_id, articles = db_with_articles
        _run(db_path, child_id, articles, sample_ratings, sample_brief)

        with get_db(db_path) as conn:
            delivery_row = conn.execute(
                "SELECT id FROM deliveries WHERE child_id = ?", (child_id,)
            ).fetchone()
            count = conn.execute(
                "SELECT COUNT(*) FROM delivery_articles WHERE delivery_id = ?",
                (delivery_row["id"],),
            ).fetchone()[0]
        assert count == len(articles)
