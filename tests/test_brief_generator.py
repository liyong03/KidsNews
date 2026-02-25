"""
Day 3 — BriefGenerator tests.
The LLM provider is always mocked; no API calls are made.
"""
from unittest.mock import MagicMock

import pytest

from kidsnews.database.models import Child, RawArticle
from kidsnews.llm.base import LLMResponse
from kidsnews.pipeline.brief_generator import (
    BriefGenerator,
    BriefOutput,
    GENERATE_BRIEF_TOOL,
)


# ─────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────

def _make_article(id: int, topic: str = "space", title: str = "",
                  snippet: str = "", source: str = "Test Source") -> RawArticle:
    return RawArticle(
        id=id,
        news_api_id=f"hash{id}",
        topic_slug=topic,
        title=title or f"Article {id}",
        url=f"https://example.com/{id}",
        source_name=source,
        content_snippet=snippet or f"Snippet for article {id}.",
    )


def _make_child(name: str = "Alex", age: int = 12) -> Child:
    return Child(
        id=1, parent_id=1, name=name, age=age,
        delivery_email="alex@test.com",
        topics=["space", "science"],
    )


def _make_brief_response(
    markdown_text: str = "## Good Morning!\n\n" + " ".join(["word"] * 200),
    audio_script: str = "Hello and welcome to today's brief.",
    word_of_day: str = "Astronaut",
    word_definition: str = "A person trained to travel to space.",
    think_about_it: str = "What would you bring to the moon?",
) -> LLMResponse:
    return LLMResponse(
        text="",
        tool_calls=[{
            "name": "generate_brief",
            "input": {
                "markdown_text": markdown_text,
                "audio_script": audio_script,
                "word_of_day": word_of_day,
                "word_definition": word_definition,
                "think_about_it": think_about_it,
            },
        }],
        model="claude-sonnet-4-6",
        usage={"input_tokens": 500, "output_tokens": 1000},
    )


def _make_mock_llm(response: LLMResponse | None = None) -> MagicMock:
    mock = MagicMock()
    mock.complete.return_value = response or _make_brief_response()
    return mock


# ─────────────────────────────────────────────────────────────
# Happy path — generate()
# ─────────────────────────────────────────────────────────────

class TestGenerate:

    def test_returns_brief_output(self):
        articles = [_make_article(i) for i in range(1, 5)]
        child = _make_child()
        brief = BriefGenerator(_make_mock_llm()).generate(articles, child, "2026-02-23")
        assert isinstance(brief, BriefOutput)

    def test_populates_all_fields(self):
        child = _make_child()
        mock_llm = _make_mock_llm(_make_brief_response(
            word_of_day="Gravity",
            word_definition="The force that pulls things toward Earth.",
            think_about_it="How does gravity affect your daily life?",
        ))
        brief = BriefGenerator(mock_llm).generate([_make_article(1)], child, "2026-02-23")

        assert brief.word_of_day == "Gravity"
        assert brief.word_definition == "The force that pulls things toward Earth."
        assert brief.think_about_it == "How does gravity affect your daily life?"

    def test_estimated_read_minutes_calculated(self):
        # 400-word text → 2.0 minutes (400 / 200)
        words = " ".join(["word"] * 400)
        mock_llm = _make_mock_llm(_make_brief_response(markdown_text=words))
        brief = BriefGenerator(mock_llm).generate([_make_article(1)], _make_child(), "2026-02-23")
        assert brief.estimated_read_minutes == 2.0

    def test_calls_llm_with_generate_brief_tool(self):
        mock_llm = _make_mock_llm()
        BriefGenerator(mock_llm).generate([_make_article(1)], _make_child(), "2026-02-23")

        call_kwargs = mock_llm.complete.call_args.kwargs
        tool_names = [t["name"] for t in call_kwargs["tools"]]
        assert "generate_brief" in tool_names

    def test_system_prompt_contains_child_name_and_age(self):
        child = _make_child(name="Jordan", age=11)
        mock_llm = _make_mock_llm()
        BriefGenerator(mock_llm).generate([_make_article(1)], child, "2026-02-23")

        system = mock_llm.complete.call_args.kwargs["system"]
        assert "Jordan" in system
        assert "11" in system

    def test_system_prompt_contains_date(self):
        mock_llm = _make_mock_llm()
        BriefGenerator(mock_llm).generate([_make_article(1)], _make_child(), "2026-02-23")

        system = mock_llm.complete.call_args.kwargs["system"]
        assert "2026-02-23" in system

    def test_raises_if_no_tool_calls(self):
        mock_llm = MagicMock()
        mock_llm.complete.return_value = LLMResponse(
            text="Here is your brief...",
            tool_calls=[],
            model="claude-sonnet-4-6",
            usage={"input_tokens": 10, "output_tokens": 100},
        )
        with pytest.raises(RuntimeError, match="no tool calls"):
            BriefGenerator(mock_llm).generate([_make_article(1)], _make_child(), "2026-02-23")


# ─────────────────────────────────────────────────────────────
# Prompt construction — _build_prompt()
# ─────────────────────────────────────────────────────────────

class TestBuildPrompt:

    def test_includes_article_count(self):
        articles = [_make_article(i) for i in range(1, 6)]
        assert "5" in BriefGenerator._build_prompt(articles)

    def test_includes_all_titles(self):
        articles = [
            _make_article(1, title="NASA Finds Water on Mars"),
            _make_article(2, title="Kids Win National Chess Championship"),
        ]
        prompt = BriefGenerator._build_prompt(articles)
        assert "NASA Finds Water on Mars" in prompt
        assert "Kids Win National Chess Championship" in prompt

    def test_includes_topic_slugs_uppercased(self):
        prompt = BriefGenerator._build_prompt([_make_article(1, topic="science")])
        assert "SCIENCE" in prompt

    def test_includes_source_name(self):
        article = _make_article(1, source="BBC News")
        assert "BBC News" in BriefGenerator._build_prompt([article])

    def test_includes_snippet(self):
        article = _make_article(1, snippet="Scientists discovered a new species of fish.")
        assert "Scientists discovered a new species of fish." in BriefGenerator._build_prompt([article])

    def test_no_snippet_shows_placeholder(self):
        article = _make_article(1)
        article.content_snippet = ""
        assert "(no snippet)" in BriefGenerator._build_prompt([article])


# ─────────────────────────────────────────────────────────────
# Output parsing — _parse_response()
# ─────────────────────────────────────────────────────────────

class TestParseResponse:

    def test_parses_all_fields_correctly(self):
        response = _make_brief_response(
            markdown_text="# Brief\n\nSome content here.",
            audio_script="Welcome to today's news.",
            word_of_day="Orbit",
            word_definition="A curved path around a planet.",
            think_about_it="Why do satellites stay in orbit?",
        )
        brief = BriefGenerator._parse_response(response)

        assert brief.markdown_text == "# Brief\n\nSome content here."
        assert brief.audio_script == "Welcome to today's news."
        assert brief.word_of_day == "Orbit"
        assert brief.word_definition == "A curved path around a planet."
        assert brief.think_about_it == "Why do satellites stay in orbit?"

    def test_missing_optional_fields_default_to_empty_string(self):
        response = LLMResponse(
            text="",
            tool_calls=[{"name": "generate_brief", "input": {
                "markdown_text": "content",
                "audio_script": "audio",
            }}],
            model="claude-sonnet-4-6",
            usage={},
        )
        brief = BriefGenerator._parse_response(response)
        assert brief.word_of_day == ""
        assert brief.word_definition == ""
        assert brief.think_about_it == ""

    def test_raises_on_empty_tool_calls(self):
        response = LLMResponse(text="oops", tool_calls=[], model="m", usage={})
        with pytest.raises(RuntimeError):
            BriefGenerator._parse_response(response)

    def test_estimated_minutes_zero_for_empty_text(self):
        response = _make_brief_response(markdown_text="")
        brief = BriefGenerator._parse_response(response)
        assert brief.estimated_read_minutes == 0.0
