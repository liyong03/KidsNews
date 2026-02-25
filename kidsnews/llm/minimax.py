from .anthropic import AnthropicProvider
from .base import LLMProvider, LLMResponse
from .openai import OpenAIProvider


class MiniMaxProvider(LLMProvider):
    """Adapter for MiniMax, which exposes two API styles depending on key type.

    Coding Plan keys (prefix sk-cp-) use the Anthropic-compatible endpoint:
        https://api.minimax.io/anthropic
    Pay-as-you-go keys use the OpenAI-compatible endpoint:
        https://api.minimax.io/v1

    The endpoint determines the billing path, not the key itself.
    Same key, different endpoint, different billing system.
    """

    ANTHROPIC_BASE_URL = "https://api.minimax.io/anthropic"
    OPENAI_BASE_URL = "https://api.minimax.io/v1"

    def __init__(self, api_key: str, model: str):
        if api_key.startswith("sk-cp-"):
            # Coding Plan key → Anthropic-compatible endpoint
            self._delegate: LLMProvider = AnthropicProvider(
                api_key=api_key,
                model=model,
                base_url=self.ANTHROPIC_BASE_URL,
            )
        else:
            # Pay-as-you-go key → OpenAI-compatible endpoint
            self._delegate = OpenAIProvider(
                api_key=api_key,
                model=model,
                base_url=self.OPENAI_BASE_URL,
            )

    def complete(
        self,
        system: str,
        messages: list[dict],
        tools: list[dict] | None = None,
        temperature: float = 0.3,
        max_tokens: int = 4096,
    ) -> LLMResponse:
        return self._delegate.complete(
            system=system,
            messages=messages,
            tools=tools,
            temperature=temperature,
            max_tokens=max_tokens,
        )
