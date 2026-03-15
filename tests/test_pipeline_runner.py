"""
Pipeline runner tests — focuses on the shared news pre-fetch optimization
and prefetched_articles filtering.
"""
from unittest.mock import MagicMock, patch

import pytest

from kidsnews.database.models import Child, Delivery, RawArticle


# ── Helpers ──────────────────────────────────────────────────

def _make_article(id: int, topic: str) -> RawArticle:
    return RawArticle(
        id=id,
        news_api_id=f"hash_{id}",
        topic_slug=topic,
        title=f"Article {id}",
        url=f"https://example.com/{id}",
        source_name="Test",
        published_at="2026-03-15T00:00:00Z",
        content_snippet="Some content.",
    )


def _make_child(id: int, topics: list[str]) -> Child:
    return Child(
        id=id, parent_id=1, name=f"Child{id}", age=12,
        delivery_email=f"child{id}@example.com",
        topics=topics,
    )


def _insert_child(db_path: str, child: Child) -> None:
    """Insert a parent (if needed) and child with topic links into the test DB."""
    from kidsnews.database.db import get_db
    with get_db(db_path) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO parents (id, email, password_hash, full_name) "
            "VALUES (?, ?, ?, ?)",
            (child.parent_id, "parent@example.com", "hash", "Parent"),
        )
        conn.execute(
            "INSERT INTO children (id, parent_id, name, age, delivery_email) "
            "VALUES (?, ?, ?, ?, ?)",
            (child.id, child.parent_id, child.name, child.age, child.delivery_email),
        )
        for slug in child.topics:
            row = conn.execute("SELECT id FROM topics WHERE slug = ?", (slug,)).fetchone()
            if row:
                conn.execute(
                    "INSERT OR IGNORE INTO child_topics (child_id, topic_id) VALUES (?, ?)",
                    (child.id, row["id"]),
                )


# ── Pre-fetch: run_all_active_children ───────────────────────

class TestSharedNewsFetch:

    @patch("kidsnews.pipeline.runner.EmailSender")
    @patch("kidsnews.pipeline.runner.PodcastGenerator")
    @patch("kidsnews.pipeline.runner.BriefGenerator")
    @patch("kidsnews.pipeline.runner.EditorialEngine")
    @patch("kidsnews.pipeline.runner.get_llm_provider")
    @patch("kidsnews.pipeline.runner.NewsFetcher")
    def test_news_fetched_once_for_all_children(
        self, MockFetcher, mock_llm, MockEditorial, MockBrief, MockPodcast, MockEmail,
        tmp_db,
    ):
        """With 2 children sharing topics, NewsFetcher.fetch is called once (pre-fetch)."""
        from kidsnews.pipeline.runner import PipelineRunner

        child1 = _make_child(1, ["space", "science"])
        child2 = _make_child(2, ["science", "animals"])
        _insert_child(tmp_db, child1)
        _insert_child(tmp_db, child2)

        articles = [
            _make_article(1, "space"),
            _make_article(2, "science"),
            _make_article(3, "animals"),
        ]
        fetcher_instance = MockFetcher.return_value
        fetcher_instance.fetch.return_value = articles

        # Editorial returns all articles as approved
        editorial_instance = MockEditorial.return_value
        editorial_instance.rate_and_select.side_effect = lambda arts, age, **kw: (
            arts, []
        )

        # Brief returns a minimal result
        brief_result = MagicMock()
        brief_result.markdown_text = "Test brief"
        brief_result.audio_script = "Test audio"
        brief_result.word_of_day = "test"
        brief_result.word_definition = "a test"
        brief_result.think_about_it = "Why?"
        brief_result.estimated_read_minutes = 1.0
        MockBrief.return_value.generate.return_value = brief_result

        MockPodcast.return_value.generate.return_value = None
        MockEmail.return_value.send.return_value = "msg-id"

        runner = PipelineRunner(db_path=tmp_db)
        deliveries = runner.run_all_active_children("2026-03-15", max_workers=1)

        # NewsFetcher.fetch called exactly once (pre-fetch), not per child
        assert fetcher_instance.fetch.call_count == 1
        # All 3 unique topics were included
        fetched_topics = set(fetcher_instance.fetch.call_args[0][0])
        assert fetched_topics == {"space", "science", "animals"}
        assert len(deliveries) == 2


# ── Prefetched articles filtering ────────────────────────────

class TestPrefetchedArticlesFiltering:

    @patch("kidsnews.pipeline.runner.EmailSender")
    @patch("kidsnews.pipeline.runner.PodcastGenerator")
    @patch("kidsnews.pipeline.runner.BriefGenerator")
    @patch("kidsnews.pipeline.runner.EditorialEngine")
    @patch("kidsnews.pipeline.runner.get_llm_provider")
    @patch("kidsnews.pipeline.runner.NewsFetcher")
    def test_filters_articles_by_child_topics(
        self, MockFetcher, mock_llm, MockEditorial, MockBrief, MockPodcast, MockEmail,
        tmp_db,
    ):
        """When prefetched_articles is provided, only articles matching the
        child's topics are passed to the editorial engine."""
        from kidsnews.pipeline.runner import PipelineRunner

        child = _make_child(1, ["space"])
        _insert_child(tmp_db, child)

        space_article = _make_article(1, "space")
        science_article = _make_article(2, "science")  # should be filtered out
        prefetched = [space_article, science_article]

        editorial_instance = MockEditorial.return_value
        editorial_instance.rate_and_select.side_effect = lambda arts, age, **kw: (
            arts, []
        )

        brief_result = MagicMock()
        brief_result.markdown_text = "Brief"
        brief_result.audio_script = "Audio"
        brief_result.word_of_day = "w"
        brief_result.word_definition = "d"
        brief_result.think_about_it = "?"
        brief_result.estimated_read_minutes = 1.0
        MockBrief.return_value.generate.return_value = brief_result
        MockPodcast.return_value.generate.return_value = None
        MockEmail.return_value.send.return_value = "msg-id"

        runner = PipelineRunner(db_path=tmp_db)
        runner.run_for_child(1, "2026-03-15", prefetched_articles=prefetched)

        # NewsFetcher should NOT have been called
        fetcher_instance = MockFetcher.return_value
        fetcher_instance.fetch.assert_not_called()

        # Editorial should only see the space article
        call_args = editorial_instance.rate_and_select.call_args
        passed_articles = call_args[0][0]
        assert len(passed_articles) == 1
        assert passed_articles[0].topic_slug == "space"

    @patch("kidsnews.pipeline.runner.EmailSender")
    @patch("kidsnews.pipeline.runner.PodcastGenerator")
    @patch("kidsnews.pipeline.runner.BriefGenerator")
    @patch("kidsnews.pipeline.runner.EditorialEngine")
    @patch("kidsnews.pipeline.runner.get_llm_provider")
    @patch("kidsnews.pipeline.runner.NewsFetcher")
    def test_no_prefetch_still_fetches(
        self, MockFetcher, mock_llm, MockEditorial, MockBrief, MockPodcast, MockEmail,
        tmp_db,
    ):
        """Without prefetched_articles, NewsFetcher.fetch is called normally."""
        from kidsnews.pipeline.runner import PipelineRunner

        child = _make_child(1, ["space"])
        _insert_child(tmp_db, child)

        articles = [_make_article(1, "space")]
        fetcher_instance = MockFetcher.return_value
        fetcher_instance.fetch.return_value = articles

        editorial_instance = MockEditorial.return_value
        editorial_instance.rate_and_select.side_effect = lambda arts, age, **kw: (
            arts, []
        )

        brief_result = MagicMock()
        brief_result.markdown_text = "Brief"
        brief_result.audio_script = "Audio"
        brief_result.word_of_day = "w"
        brief_result.word_definition = "d"
        brief_result.think_about_it = "?"
        brief_result.estimated_read_minutes = 1.0
        MockBrief.return_value.generate.return_value = brief_result
        MockPodcast.return_value.generate.return_value = None
        MockEmail.return_value.send.return_value = "msg-id"

        runner = PipelineRunner(db_path=tmp_db)
        runner.run_for_child(1, "2026-03-15")

        fetcher_instance.fetch.assert_called_once()
