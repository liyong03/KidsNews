"""
Day 2 — EditorialEngine tests.
The LLM provider is always mocked; no API calls are made.
"""
from unittest.mock import MagicMock

import pytest

from kidsnews.database.models import RawArticle
from kidsnews.llm.base import LLMResponse


# ─────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────

def _make_article(id: int, title: str = "", snippet: str = "") -> RawArticle:
    return RawArticle(
        id=id,
        news_api_id=f"hash{id}",
        topic_slug="space",
        title=title or f"Article {id}",
        url=f"https://example.com/{id}",
        content_snippet=snippet or f"Snippet for article {id}.",
    )


def _make_llm_response(ratings: list[dict]) -> LLMResponse:
    """Build a mock LLMResponse with the given ratings in the tool call."""
    return LLMResponse(
        text="",
        tool_calls=[{"name": "rate_articles", "input": {"ratings": ratings}}],
        model="claude-sonnet-4-6",
        usage={"input_tokens": 100, "output_tokens": 50},
    )


def _make_mock_llm(ratings: list[dict]) -> MagicMock:
    mock = MagicMock()
    mock.complete.return_value = _make_llm_response(ratings)
    return mock


def _make_rating(article_id: int, is_safe: bool, age_score: int,
                 headline: str = "Headline", flag_reason: str | None = None) -> dict:
    r = {
        "article_id": article_id,
        "is_safe": is_safe,
        "age_score": age_score,
        "simplified_headline": headline,
    }
    if flag_reason:
        r["flag_reason"] = flag_reason
    return r


# ─────────────────────────────────────────────────────────────
# Filtering behaviour
# ─────────────────────────────────────────────────────────────

class TestFiltering:

    def test_filters_unsafe_articles(self):
        from kidsnews.pipeline.editorial import EditorialEngine
        articles = [_make_article(i) for i in range(1, 11)]  # 10 articles
        llm_ratings = [
            _make_rating(i, is_safe=(i <= 7), age_score=4)
            for i in range(1, 11)
        ]
        engine = EditorialEngine(_make_mock_llm(llm_ratings))
        approved, all_ratings = engine.rate_and_select(articles, child_age=12)

        assert len(approved) == 6  # capped at max_articles_in_brief=6 (safe ones: 7)
        approved_ids = {a.id for a in approved}
        for unsafe_id in [8, 9, 10]:
            assert unsafe_id not in approved_ids

    def test_filters_low_age_score(self):
        from kidsnews.pipeline.editorial import EditorialEngine
        articles = [_make_article(i) for i in range(1, 6)]
        llm_ratings = [
            _make_rating(1, is_safe=True, age_score=5),
            _make_rating(2, is_safe=True, age_score=4),
            _make_rating(3, is_safe=True, age_score=2),  # below min (3)
            _make_rating(4, is_safe=True, age_score=1),  # below min
            _make_rating(5, is_safe=True, age_score=3),  # exactly at min — keep
        ]
        engine = EditorialEngine(_make_mock_llm(llm_ratings))
        approved, _ = engine.rate_and_select(articles, child_age=12)

        approved_ids = {a.id for a in approved}
        assert 1 in approved_ids
        assert 2 in approved_ids
        assert 5 in approved_ids
        assert 3 not in approved_ids  # age_score=2 < min_age_score=3
        assert 4 not in approved_ids  # age_score=1 < min_age_score=3

    def test_respects_max_articles(self):
        from kidsnews.pipeline.editorial import EditorialEngine
        articles = [_make_article(i) for i in range(1, 11)]
        llm_ratings = [_make_rating(i, is_safe=True, age_score=4) for i in range(1, 11)]

        engine = EditorialEngine(_make_mock_llm(llm_ratings))
        approved, _ = engine.rate_and_select(articles, child_age=12, max_articles=4)

        assert len(approved) == 4

    def test_returns_highest_scored_articles_first(self):
        from kidsnews.pipeline.editorial import EditorialEngine
        articles = [_make_article(i) for i in range(1, 6)]
        llm_ratings = [
            _make_rating(1, is_safe=True, age_score=3),
            _make_rating(2, is_safe=True, age_score=5),
            _make_rating(3, is_safe=True, age_score=4),
            _make_rating(4, is_safe=True, age_score=5),
            _make_rating(5, is_safe=True, age_score=2),  # below min, excluded
        ]
        engine = EditorialEngine(_make_mock_llm(llm_ratings))
        approved, _ = engine.rate_and_select(articles, child_age=12, max_articles=3)

        assert len(approved) == 3
        # First two should be the age_score=5 articles
        assert approved[0].id in {2, 4}
        assert approved[1].id in {2, 4}
        assert approved[2].id == 3  # age_score=4

    def test_all_ratings_returned_including_filtered(self):
        from kidsnews.pipeline.editorial import EditorialEngine
        articles = [_make_article(i) for i in range(1, 4)]
        llm_ratings = [
            _make_rating(1, is_safe=True, age_score=5),
            _make_rating(2, is_safe=False, age_score=1, flag_reason="graphic violence"),
            _make_rating(3, is_safe=True, age_score=2),
        ]
        engine = EditorialEngine(_make_mock_llm(llm_ratings))
        approved, all_ratings = engine.rate_and_select(articles, child_age=12)

        assert len(all_ratings) == 3   # all 3 returned
        assert len(approved) == 1      # only id=1 passes both filters


# ─────────────────────────────────────────────────────────────
# Edge cases
# ─────────────────────────────────────────────────────────────

class TestEdgeCases:

    def test_handles_empty_article_list(self):
        from kidsnews.pipeline.editorial import EditorialEngine
        mock_llm = MagicMock()
        engine = EditorialEngine(mock_llm)
        approved, ratings = engine.rate_and_select([], child_age=12)

        assert approved == []
        assert ratings == []
        mock_llm.complete.assert_not_called()

    def test_handles_no_tool_calls_in_response(self):
        from kidsnews.pipeline.editorial import EditorialEngine
        mock_llm = MagicMock()
        mock_llm.complete.return_value = LLMResponse(
            text="I cannot rate these.",
            tool_calls=[],
            model="claude-sonnet-4-6",
            usage={"input_tokens": 10, "output_tokens": 5},
        )
        articles = [_make_article(1)]
        engine = EditorialEngine(mock_llm)
        approved, ratings = engine.rate_and_select(articles, child_age=12)

        assert approved == []
        assert ratings == []  # graceful empty return

    def test_ignores_ratings_for_unknown_article_ids(self):
        from kidsnews.pipeline.editorial import EditorialEngine
        articles = [_make_article(1)]
        llm_ratings = [
            _make_rating(1,   is_safe=True, age_score=5),
            _make_rating(999, is_safe=True, age_score=5),  # unknown id
        ]
        engine = EditorialEngine(_make_mock_llm(llm_ratings))
        _, all_ratings = engine.rate_and_select(articles, child_age=12)

        rating_article_ids = {r.raw_article_id for r in all_ratings}
        assert 999 not in rating_article_ids
        assert 1 in rating_article_ids

    def test_age_score_clamped_to_1_5(self):
        from kidsnews.pipeline.editorial import EditorialEngine
        articles = [_make_article(1), _make_article(2)]
        llm_ratings = [
            {"article_id": 1, "is_safe": True, "age_score": 99,  "simplified_headline": "H"},
            {"article_id": 2, "is_safe": True, "age_score": -5,  "simplified_headline": "H"},
        ]
        engine = EditorialEngine(_make_mock_llm(llm_ratings))
        _, all_ratings = engine.rate_and_select(articles, child_age=12)

        scores = {r.raw_article_id: r.age_score for r in all_ratings}
        assert scores[1] == 5   # clamped from 99 → 5
        assert scores[2] == 1   # clamped from -5 → 1


# ─────────────────────────────────────────────────────────────
# Rating model
# ─────────────────────────────────────────────────────────────

class TestRatingModel:

    def test_simplified_headline_stored(self):
        from kidsnews.pipeline.editorial import EditorialEngine
        articles = [_make_article(1)]
        llm_ratings = [
            _make_rating(1, is_safe=True, age_score=5,
                         headline="Robots Found on Mars!")
        ]
        engine = EditorialEngine(_make_mock_llm(llm_ratings))
        _, all_ratings = engine.rate_and_select(articles, child_age=12)

        assert all_ratings[0].simplified_headline == "Robots Found on Mars!"

    def test_flag_reason_stored_for_unsafe(self):
        from kidsnews.pipeline.editorial import EditorialEngine
        articles = [_make_article(1)]
        llm_ratings = [
            _make_rating(1, is_safe=False, age_score=1,
                         flag_reason="graphic violence described in detail")
        ]
        engine = EditorialEngine(_make_mock_llm(llm_ratings))
        _, all_ratings = engine.rate_and_select(articles, child_age=12)

        assert all_ratings[0].flag_reason == "graphic violence described in detail"

    def test_flag_reason_none_when_safe(self):
        from kidsnews.pipeline.editorial import EditorialEngine
        articles = [_make_article(1)]
        llm_ratings = [_make_rating(1, is_safe=True, age_score=5)]
        engine = EditorialEngine(_make_mock_llm(llm_ratings))
        _, all_ratings = engine.rate_and_select(articles, child_age=12)

        assert all_ratings[0].flag_reason is None


# ─────────────────────────────────────────────────────────────
# Prompt construction
# ─────────────────────────────────────────────────────────────

class TestPromptConstruction:

    def test_prompt_contains_child_age(self):
        from kidsnews.pipeline.editorial import EditorialEngine
        mock_llm = _make_mock_llm([])
        articles = [_make_article(1, title="Test Article")]
        engine = EditorialEngine(mock_llm)
        engine.rate_and_select(articles, child_age=11)

        call_args = mock_llm.complete.call_args
        user_content = call_args.kwargs["messages"][0]["content"]
        assert "11" in user_content

    def test_prompt_contains_article_titles(self):
        from kidsnews.pipeline.editorial import EditorialEngine
        mock_llm = _make_mock_llm([])
        articles = [
            _make_article(1, title="NASA Finds Water on Mars"),
            _make_article(2, title="Teen Wins Science Fair"),
        ]
        engine = EditorialEngine(mock_llm)
        engine.rate_and_select(articles, child_age=12)

        call_args = mock_llm.complete.call_args
        user_content = call_args.kwargs["messages"][0]["content"]
        assert "NASA Finds Water on Mars" in user_content
        assert "Teen Wins Science Fair" in user_content

    def test_rate_articles_tool_passed_to_llm(self):
        from kidsnews.pipeline.editorial import EditorialEngine, RATE_ARTICLES_TOOL
        mock_llm = _make_mock_llm([])
        articles = [_make_article(1)]
        engine = EditorialEngine(mock_llm)
        engine.rate_and_select(articles, child_age=12)

        call_args = mock_llm.complete.call_args
        tools = call_args.kwargs["tools"]
        assert len(tools) == 1
        assert tools[0]["name"] == "rate_articles"
