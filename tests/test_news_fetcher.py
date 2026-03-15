"""
Day 2 — NewsFetcher tests.
All NewsAPI calls are mocked; a real temporary SQLite DB is used.
"""
import json
import sqlite3
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# Load sample articles fixture once at module level
_FIXTURE_PATH = Path(__file__).parent / "fixtures" / "sample_articles.json"
SAMPLE_ARTICLES = json.loads(_FIXTURE_PATH.read_text())


def _make_api_item(article: dict) -> dict:
    """Strip _expected_* keys so the dict looks like a real NewsAPI response."""
    return {k: v for k, v in article.items() if not k.startswith("_")}


def _make_mock_client(articles: list[dict]) -> MagicMock:
    mock = MagicMock()
    mock.get_everything.return_value = {"articles": articles}
    return mock


# ─────────────────────────────────────────────────────────────
# TOPIC_QUERIES mapping
# ─────────────────────────────────────────────────────────────

class TestTopicQueries:

    def test_all_slugs_covered(self):
        from kidsnews.pipeline.news_fetcher import NewsFetcher
        expected = {
            "space", "animals", "science", "technology", "environment",
            "history", "sports", "arts", "world", "health", "inventions", "oceans",
        }
        assert set(NewsFetcher.TOPIC_QUERIES.keys()) == expected

    def test_space_query_contains_nasa(self):
        from kidsnews.pipeline.news_fetcher import NewsFetcher
        assert "NASA" in NewsFetcher.TOPIC_QUERIES["space"]

    def test_space_query_contains_rocket(self):
        from kidsnews.pipeline.news_fetcher import NewsFetcher
        assert "rocket" in NewsFetcher.TOPIC_QUERIES["space"].lower()

    def test_all_queries_are_nonempty_strings(self):
        from kidsnews.pipeline.news_fetcher import NewsFetcher
        for slug, query in NewsFetcher.TOPIC_QUERIES.items():
            assert isinstance(query, str) and len(query) > 0, \
                f"Query for '{slug}' is empty"


# ─────────────────────────────────────────────────────────────
# fetch() — happy path
# ─────────────────────────────────────────────────────────────

class TestFetchHappyPath:

    def test_returns_list_of_raw_articles(self, tmp_db):
        from kidsnews.pipeline.news_fetcher import NewsFetcher
        from kidsnews.database.models import RawArticle
        api_items = [_make_api_item(SAMPLE_ARTICLES[0])]  # 1 safe space article
        client = _make_mock_client(api_items)

        fetcher = NewsFetcher(db_path=tmp_db, client=client)
        articles = fetcher.fetch(["space"], "2026-02-23")

        assert len(articles) == 1
        assert isinstance(articles[0], RawArticle)

    def test_returned_article_has_correct_fields(self, tmp_db):
        from kidsnews.pipeline.news_fetcher import NewsFetcher
        item = _make_api_item(SAMPLE_ARTICLES[0])
        client = _make_mock_client([item])

        fetcher = NewsFetcher(db_path=tmp_db, client=client)
        articles = fetcher.fetch(["space"], "2026-02-23")

        a = articles[0]
        assert a.title == item["title"]
        assert a.url == item["url"]
        assert a.source_name == item["source"]["name"]
        assert a.topic_slug == "space"

    def test_article_saved_to_database(self, tmp_db):
        from kidsnews.pipeline.news_fetcher import NewsFetcher
        api_items = [_make_api_item(SAMPLE_ARTICLES[0])]
        client = _make_mock_client(api_items)

        fetcher = NewsFetcher(db_path=tmp_db, client=client)
        fetcher.fetch(["space"], "2026-02-23")

        conn = sqlite3.connect(tmp_db)
        count = conn.execute("SELECT COUNT(*) FROM raw_articles").fetchone()[0]
        conn.close()
        assert count == 1

    def test_fetches_multiple_topics(self, tmp_db):
        from kidsnews.pipeline.news_fetcher import NewsFetcher
        space_item  = _make_api_item(SAMPLE_ARTICLES[0])  # space
        science_item = _make_api_item(SAMPLE_ARTICLES[1])  # science (different URL)

        mock_client = MagicMock()
        # Use function-based side_effect so order doesn't matter with parallel fetch
        def _get_everything(q, **kwargs):
            if "NASA" in q:
                return {"articles": [space_item]}
            return {"articles": [science_item]}
        mock_client.get_everything.side_effect = _get_everything

        fetcher = NewsFetcher(db_path=tmp_db, client=mock_client)
        articles = fetcher.fetch(["space", "science"], "2026-02-23")

        assert len(articles) == 2
        assert mock_client.get_everything.call_count == 2

    def test_content_snippet_truncated_to_500_chars(self, tmp_db):
        from kidsnews.pipeline.news_fetcher import NewsFetcher
        long_content_item = {
            "title": "Test",
            "url": "https://example.com/long",
            "source": {"name": "Test"},
            "publishedAt": "2026-02-23T00:00:00Z",
            "content": "x" * 1000,
            "description": None,
        }
        client = _make_mock_client([long_content_item])
        fetcher = NewsFetcher(db_path=tmp_db, client=client)
        articles = fetcher.fetch(["science"], "2026-02-23")

        assert len(articles[0].content_snippet) <= 500

    def test_uses_description_when_content_absent(self, tmp_db):
        from kidsnews.pipeline.news_fetcher import NewsFetcher
        item = {
            "title": "Test",
            "url": "https://example.com/desc-only",
            "source": {"name": "Test"},
            "publishedAt": "2026-02-23T00:00:00Z",
            "content": None,
            "description": "A brief description of the article.",
        }
        client = _make_mock_client([item])
        fetcher = NewsFetcher(db_path=tmp_db, client=client)
        articles = fetcher.fetch(["science"], "2026-02-23")

        assert articles[0].content_snippet == "A brief description of the article."


# ─────────────────────────────────────────────────────────────
# Deduplication
# ─────────────────────────────────────────────────────────────

class TestDeduplication:

    def test_deduplicates_same_url_in_api_response(self, tmp_db):
        from kidsnews.pipeline.news_fetcher import NewsFetcher
        item = _make_api_item(SAMPLE_ARTICLES[0])
        duplicate = {**item, "title": "Duplicate Title"}  # same URL, different title
        client = _make_mock_client([item, duplicate])

        fetcher = NewsFetcher(db_path=tmp_db, client=client)
        articles = fetcher.fetch(["space"], "2026-02-23")

        assert len(articles) == 1
        # Only 1 row in DB
        conn = sqlite3.connect(tmp_db)
        count = conn.execute("SELECT COUNT(*) FROM raw_articles").fetchone()[0]
        conn.close()
        assert count == 1

    def test_deduplicates_same_url_across_topics(self, tmp_db):
        from kidsnews.pipeline.news_fetcher import NewsFetcher
        item = _make_api_item(SAMPLE_ARTICLES[0])  # will be returned for both topics

        mock_client = MagicMock()
        mock_client.get_everything.return_value = {"articles": [item]}

        fetcher = NewsFetcher(db_path=tmp_db, client=mock_client)
        articles = fetcher.fetch(["space", "science"], "2026-02-23")

        assert len(articles) == 1
        conn = sqlite3.connect(tmp_db)
        count = conn.execute("SELECT COUNT(*) FROM raw_articles").fetchone()[0]
        conn.close()
        assert count == 1

    def test_skips_cached_articles_on_second_fetch(self, tmp_db):
        from kidsnews.pipeline.news_fetcher import NewsFetcher
        items = [_make_api_item(SAMPLE_ARTICLES[0]), _make_api_item(SAMPLE_ARTICLES[1])]
        client = _make_mock_client(items)

        fetcher = NewsFetcher(db_path=tmp_db, client=client)
        fetcher.fetch(["space"], "2026-02-23")

        # Second fetch with same articles
        articles2 = fetcher.fetch(["space"], "2026-02-23")

        conn = sqlite3.connect(tmp_db)
        count = conn.execute("SELECT COUNT(*) FROM raw_articles").fetchone()[0]
        conn.close()
        assert count == 2       # still 2 rows, not 4
        assert len(articles2) == 2   # still returns the articles (from DB)


# ─────────────────────────────────────────────────────────────
# Edge cases and error handling
# ─────────────────────────────────────────────────────────────

class TestEdgeCases:

    def test_skips_articles_with_no_url(self, tmp_db):
        from kidsnews.pipeline.news_fetcher import NewsFetcher
        items = [
            {"title": "No URL Article", "url": "", "source": {"name": "X"},
             "publishedAt": "2026-02-23T00:00:00Z", "content": "text"},
            _make_api_item(SAMPLE_ARTICLES[0]),  # valid article
        ]
        client = _make_mock_client(items)
        fetcher = NewsFetcher(db_path=tmp_db, client=client)
        articles = fetcher.fetch(["space"], "2026-02-23")

        # Only the valid article should come back
        assert len(articles) == 1

    def test_returns_empty_list_when_api_returns_nothing(self, tmp_db):
        from kidsnews.pipeline.news_fetcher import NewsFetcher
        client = _make_mock_client([])
        fetcher = NewsFetcher(db_path=tmp_db, client=client)
        articles = fetcher.fetch(["space"], "2026-02-23")

        assert articles == []

    def test_handles_api_exception_gracefully(self, tmp_db):
        from kidsnews.pipeline.news_fetcher import NewsFetcher
        mock_client = MagicMock()
        mock_client.get_everything.side_effect = Exception("Network error")

        fetcher = NewsFetcher(db_path=tmp_db, client=mock_client)
        articles = fetcher.fetch(["space"], "2026-02-23")  # must not raise

        assert articles == []

    def test_handles_missing_source_name(self, tmp_db):
        from kidsnews.pipeline.news_fetcher import NewsFetcher
        item = {
            "title": "Test",
            "url": "https://example.com/no-source",
            "source": None,   # source can be None in some NewsAPI responses
            "publishedAt": "2026-02-23T00:00:00Z",
            "content": "test content",
        }
        client = _make_mock_client([item])
        fetcher = NewsFetcher(db_path=tmp_db, client=client)
        articles = fetcher.fetch(["science"], "2026-02-23")

        assert articles[0].source_name == ""

    def test_news_api_id_is_url_hash(self, tmp_db):
        import hashlib
        from kidsnews.pipeline.news_fetcher import NewsFetcher
        item = _make_api_item(SAMPLE_ARTICLES[0])
        expected_id = hashlib.md5(item["url"].encode()).hexdigest()

        client = _make_mock_client([item])
        fetcher = NewsFetcher(db_path=tmp_db, client=client)
        articles = fetcher.fetch(["space"], "2026-02-23")

        assert articles[0].news_api_id == expected_id
