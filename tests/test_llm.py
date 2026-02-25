"""
Day 2 — LLM provider layer tests.
No real API calls are made; all SDK clients are mocked.
"""
import json
import os
from unittest.mock import MagicMock, patch

import pytest


# ─────────────────────────────────────────────────────────────
# Helpers / shared data
# ─────────────────────────────────────────────────────────────

SAMPLE_TOOL = {
    "name": "rate_articles",
    "description": "Rate articles for kids.",
    "input_schema": {
        "type": "object",
        "properties": {
            "ratings": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "article_id": {"type": "integer"},
                        "is_safe":    {"type": "boolean"},
                        "age_score":  {"type": "integer"},
                    },
                    "required": ["article_id", "is_safe", "age_score"],
                },
            }
        },
        "required": ["ratings"],
    },
}

SAMPLE_RATINGS = [
    {"article_id": 1, "is_safe": True,  "age_score": 5, "simplified_headline": "Space discovery!"},
    {"article_id": 2, "is_safe": False, "age_score": 1, "simplified_headline": "Bad news",
     "flag_reason": "graphic violence"},
]


def _make_anthropic_tool_use_response(ratings: list[dict]) -> MagicMock:
    """Build a mock that looks like an anthropic.types.Message with a tool_use block."""
    block = MagicMock()
    block.type = "tool_use"
    block.name = "rate_articles"
    block.input = {"ratings": ratings}

    response = MagicMock()
    response.content = [block]
    response.model = "claude-sonnet-4-6"
    response.usage.input_tokens = 100
    response.usage.output_tokens = 50
    return response


def _make_openai_tool_call_response(ratings: list[dict]) -> MagicMock:
    """Build a mock that looks like an openai ChatCompletion with tool_calls."""
    tool_call = MagicMock()
    tool_call.function.name = "rate_articles"
    tool_call.function.arguments = json.dumps({"ratings": ratings})

    choice = MagicMock()
    choice.message.tool_calls = [tool_call]
    choice.message.content = None

    response = MagicMock()
    response.choices = [choice]
    response.model = "gpt-4o"
    response.usage.prompt_tokens = 100
    response.usage.completion_tokens = 50
    return response


# ─────────────────────────────────────────────────────────────
# LLMResponse dataclass
# ─────────────────────────────────────────────────────────────

class TestLLMResponse:

    def test_fields_accessible(self):
        from kidsnews.llm.base import LLMResponse
        r = LLMResponse(
            text="hello",
            tool_calls=[{"name": "foo", "input": {}}],
            model="claude-sonnet-4-6",
            usage={"input_tokens": 10, "output_tokens": 5},
        )
        assert r.text == "hello"
        assert r.tool_calls[0]["name"] == "foo"
        assert r.usage["input_tokens"] == 10


# ─────────────────────────────────────────────────────────────
# Anthropic adapter
# ─────────────────────────────────────────────────────────────

class TestAnthropicProvider:

    def test_parses_tool_use_block(self):
        from kidsnews.llm.anthropic import AnthropicProvider
        mock_client = MagicMock()
        mock_client.messages.create.return_value = (
            _make_anthropic_tool_use_response(SAMPLE_RATINGS)
        )
        with patch("kidsnews.llm.anthropic.anthropic.Anthropic", return_value=mock_client):
            provider = AnthropicProvider(api_key="sk-test", model="claude-sonnet-4-6")
            response = provider.complete(
                system="You are helpful.",
                messages=[{"role": "user", "content": "Rate these."}],
                tools=[SAMPLE_TOOL],
            )

        assert len(response.tool_calls) == 1
        assert response.tool_calls[0]["name"] == "rate_articles"
        ratings = response.tool_calls[0]["input"]["ratings"]
        assert len(ratings) == 2
        assert ratings[0]["is_safe"] is True

    def test_passes_tools_and_tool_choice_to_api(self):
        from kidsnews.llm.anthropic import AnthropicProvider
        mock_client = MagicMock()
        mock_client.messages.create.return_value = (
            _make_anthropic_tool_use_response([])
        )
        with patch("kidsnews.llm.anthropic.anthropic.Anthropic", return_value=mock_client):
            provider = AnthropicProvider(api_key="sk-test", model="m")
            provider.complete("sys", [{"role": "user", "content": "hi"}], tools=[SAMPLE_TOOL])

        call_kwargs = mock_client.messages.create.call_args.kwargs
        assert "tools" in call_kwargs
        assert call_kwargs["tool_choice"] == {"type": "any"}

    def test_no_tools_omits_tool_choice(self):
        from kidsnews.llm.anthropic import AnthropicProvider
        text_block = MagicMock()
        text_block.type = "text"
        text_block.text = "Hello!"
        mock_response = MagicMock()
        mock_response.content = [text_block]
        mock_response.model = "m"
        mock_response.usage.input_tokens = 5
        mock_response.usage.output_tokens = 5

        mock_client = MagicMock()
        mock_client.messages.create.return_value = mock_response
        with patch("kidsnews.llm.anthropic.anthropic.Anthropic", return_value=mock_client):
            provider = AnthropicProvider(api_key="sk-test", model="m")
            response = provider.complete("sys", [{"role": "user", "content": "hi"}])

        call_kwargs = mock_client.messages.create.call_args.kwargs
        assert "tool_choice" not in call_kwargs
        assert response.text == "Hello!"
        assert response.tool_calls == []

    def test_usage_fields_populated(self):
        from kidsnews.llm.anthropic import AnthropicProvider
        mock_client = MagicMock()
        mock_client.messages.create.return_value = (
            _make_anthropic_tool_use_response([])
        )
        with patch("kidsnews.llm.anthropic.anthropic.Anthropic", return_value=mock_client):
            provider = AnthropicProvider(api_key="sk-test", model="m")
            response = provider.complete("sys", [{"role": "user", "content": "hi"}])

        assert response.usage["input_tokens"] == 100
        assert response.usage["output_tokens"] == 50


# ─────────────────────────────────────────────────────────────
# OpenAI adapter
# ─────────────────────────────────────────────────────────────

class TestOpenAIProvider:

    def test_parses_tool_calls(self):
        from kidsnews.llm.openai import OpenAIProvider
        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value = (
            _make_openai_tool_call_response(SAMPLE_RATINGS)
        )
        with patch("kidsnews.llm.openai.OpenAI", return_value=mock_client):
            provider = OpenAIProvider(api_key="sk-test", model="gpt-4o")
            response = provider.complete(
                system="You are helpful.",
                messages=[{"role": "user", "content": "Rate these."}],
                tools=[SAMPLE_TOOL],
            )

        assert len(response.tool_calls) == 1
        assert response.tool_calls[0]["name"] == "rate_articles"
        assert len(response.tool_calls[0]["input"]["ratings"]) == 2

    def test_converts_tool_schema_to_openai_format(self):
        from kidsnews.llm.openai import OpenAIProvider
        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value = (
            _make_openai_tool_call_response([])
        )
        with patch("kidsnews.llm.openai.OpenAI", return_value=mock_client):
            provider = OpenAIProvider(api_key="sk-test", model="gpt-4o")
            provider.complete("sys", [{"role": "user", "content": "hi"}], tools=[SAMPLE_TOOL])

        call_kwargs = mock_client.chat.completions.create.call_args.kwargs
        tools_sent = call_kwargs["tools"]
        assert tools_sent[0]["type"] == "function"
        assert tools_sent[0]["function"]["name"] == "rate_articles"
        assert "parameters" in tools_sent[0]["function"]
        # Must NOT have "input_schema" key (that's Anthropic format)
        assert "input_schema" not in tools_sent[0]["function"]

    def test_prepends_system_message(self):
        from kidsnews.llm.openai import OpenAIProvider
        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value = (
            _make_openai_tool_call_response([])
        )
        with patch("kidsnews.llm.openai.OpenAI", return_value=mock_client):
            provider = OpenAIProvider(api_key="sk-test", model="gpt-4o")
            provider.complete("Be helpful.", [{"role": "user", "content": "hi"}])

        messages_sent = mock_client.chat.completions.create.call_args.kwargs["messages"]
        assert messages_sent[0] == {"role": "system", "content": "Be helpful."}
        assert messages_sent[1] == {"role": "user", "content": "hi"}

    def test_tool_choice_required_when_tools_provided(self):
        from kidsnews.llm.openai import OpenAIProvider
        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value = (
            _make_openai_tool_call_response([])
        )
        with patch("kidsnews.llm.openai.OpenAI", return_value=mock_client):
            provider = OpenAIProvider(api_key="sk-test", model="gpt-4o")
            provider.complete("sys", [{"role": "user", "content": "hi"}], tools=[SAMPLE_TOOL])

        call_kwargs = mock_client.chat.completions.create.call_args.kwargs
        assert call_kwargs["tool_choice"] == "required"

    def test_empty_tool_calls_returns_text(self):
        from kidsnews.llm.openai import OpenAIProvider
        choice = MagicMock()
        choice.message.tool_calls = None
        choice.message.content = "Plain text response."
        mock_response = MagicMock()
        mock_response.choices = [choice]
        mock_response.model = "gpt-4o"
        mock_response.usage.prompt_tokens = 10
        mock_response.usage.completion_tokens = 5

        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value = mock_response
        with patch("kidsnews.llm.openai.OpenAI", return_value=mock_client):
            provider = OpenAIProvider(api_key="sk-test", model="gpt-4o")
            response = provider.complete("sys", [{"role": "user", "content": "hi"}])

        assert response.text == "Plain text response."
        assert response.tool_calls == []


# ─────────────────────────────────────────────────────────────
# MiniMax adapter
# ─────────────────────────────────────────────────────────────

class TestMiniMaxProvider:
    """MiniMax has two billing paths, selected automatically by key prefix.

    sk-cp-* (Coding Plan) → Anthropic-compatible endpoint (minimax.io/anthropic)
    other keys            → OpenAI-compatible endpoint (minimax.io/v1)
    """

    # ── Pay-as-you-go keys (OpenAI-compatible endpoint) ──────────────────────

    def test_payg_key_uses_openai_endpoint(self):
        from kidsnews.llm.minimax import MiniMaxProvider
        with patch("kidsnews.llm.openai.OpenAI") as mock_openai_cls:
            MiniMaxProvider(api_key="mm-payg-key", model="MiniMax-Text-01")

        call_kwargs = mock_openai_cls.call_args.kwargs
        assert "base_url" in call_kwargs
        assert "minimax.io/v1" in call_kwargs["base_url"]

    def test_payg_key_passes_api_key(self):
        from kidsnews.llm.minimax import MiniMaxProvider
        with patch("kidsnews.llm.openai.OpenAI") as mock_openai_cls:
            MiniMaxProvider(api_key="mm-secret", model="MiniMax-Text-01")

        assert mock_openai_cls.call_args.kwargs["api_key"] == "mm-secret"

    def test_payg_key_uses_openai_tool_parsing(self):
        from kidsnews.llm.minimax import MiniMaxProvider
        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value = (
            _make_openai_tool_call_response(SAMPLE_RATINGS)
        )
        with patch("kidsnews.llm.openai.OpenAI", return_value=mock_client):
            provider = MiniMaxProvider(api_key="mm-test", model="MiniMax-Text-01")
            response = provider.complete(
                "sys", [{"role": "user", "content": "Rate."}], tools=[SAMPLE_TOOL]
            )

        assert len(response.tool_calls) == 1
        assert response.tool_calls[0]["name"] == "rate_articles"

    # ── Coding Plan keys (Anthropic-compatible endpoint) ─────────────────────

    def test_coding_plan_key_uses_anthropic_endpoint(self):
        from kidsnews.llm.minimax import MiniMaxProvider
        with patch("kidsnews.llm.anthropic.anthropic.Anthropic") as mock_anthropic_cls:
            MiniMaxProvider(api_key="sk-cp-testkey", model="MiniMax-Text-01")

        call_kwargs = mock_anthropic_cls.call_args.kwargs
        assert "base_url" in call_kwargs
        assert "minimax.io/anthropic" in call_kwargs["base_url"]

    def test_coding_plan_key_passes_api_key(self):
        from kidsnews.llm.minimax import MiniMaxProvider
        with patch("kidsnews.llm.anthropic.anthropic.Anthropic") as mock_anthropic_cls:
            MiniMaxProvider(api_key="sk-cp-secret", model="MiniMax-Text-01")

        assert mock_anthropic_cls.call_args.kwargs["api_key"] == "sk-cp-secret"

    def test_coding_plan_key_does_not_use_openai_client(self):
        from kidsnews.llm.minimax import MiniMaxProvider
        with patch("kidsnews.llm.openai.OpenAI") as mock_openai_cls, \
             patch("kidsnews.llm.anthropic.anthropic.Anthropic"):
            MiniMaxProvider(api_key="sk-cp-testkey", model="MiniMax-Text-01")

        mock_openai_cls.assert_not_called()


# ─────────────────────────────────────────────────────────────
# Provider factory
# ─────────────────────────────────────────────────────────────

class TestGetLlmProvider:

    def test_returns_anthropic_provider(self):
        from kidsnews.llm import get_llm_provider
        from kidsnews.llm.anthropic import AnthropicProvider
        with patch.dict(os.environ, {"LLM_PROVIDER": "anthropic", "ANTHROPIC_API_KEY": "sk-ant-test"}):
            with patch("kidsnews.llm.anthropic.anthropic.Anthropic"):
                # Re-read settings from env for this test
                with patch("kidsnews.llm.settings") as mock_settings:
                    mock_settings.llm_provider = "anthropic"
                    mock_settings.llm_model = "claude-sonnet-4-6"
                    mock_settings.anthropic_api_key = "sk-ant-test"
                    mock_settings.openai_api_key = ""
                    mock_settings.minimax_api_key = ""
                    provider = get_llm_provider()
        assert isinstance(provider, AnthropicProvider)

    def test_returns_openai_provider(self):
        from kidsnews.llm import get_llm_provider
        from kidsnews.llm.openai import OpenAIProvider
        with patch("kidsnews.llm.openai.OpenAI"):
            with patch("kidsnews.llm.settings") as mock_settings:
                mock_settings.llm_provider = "openai"
                mock_settings.llm_model = "gpt-4o"
                mock_settings.anthropic_api_key = ""
                mock_settings.openai_api_key = "sk-openai-test"
                mock_settings.minimax_api_key = ""
                provider = get_llm_provider()
        assert isinstance(provider, OpenAIProvider)

    def test_returns_minimax_provider(self):
        from kidsnews.llm import get_llm_provider
        from kidsnews.llm.minimax import MiniMaxProvider
        with patch("kidsnews.llm.openai.OpenAI"):
            with patch("kidsnews.llm.settings") as mock_settings:
                mock_settings.llm_provider = "minimax"
                mock_settings.llm_model = "MiniMax-Text-01"
                mock_settings.anthropic_api_key = ""
                mock_settings.openai_api_key = ""
                mock_settings.minimax_api_key = "mm-test"
                provider = get_llm_provider()
        assert isinstance(provider, MiniMaxProvider)

    def test_raises_when_api_key_missing(self):
        from kidsnews.llm import get_llm_provider
        with patch("kidsnews.llm.settings") as mock_settings:
            mock_settings.llm_provider = "anthropic"
            mock_settings.anthropic_api_key = ""   # missing!
            mock_settings.openai_api_key = ""
            mock_settings.minimax_api_key = ""
            with pytest.raises(ValueError, match="ANTHROPIC_API_KEY"):
                get_llm_provider()
