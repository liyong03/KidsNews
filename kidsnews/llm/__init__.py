from kidsnews.config import settings

from .base import LLMProvider, LLMResponse
from .anthropic import AnthropicProvider
from .openai import OpenAIProvider
from .minimax import MiniMaxProvider

__all__ = ["LLMProvider", "LLMResponse", "get_llm_provider"]

_PROVIDER_KEY_ENV = {
    "anthropic": "ANTHROPIC_API_KEY",
    "openai":    "OPENAI_API_KEY",
    "minimax":   "MINIMAX_API_KEY",
}


def get_llm_provider() -> LLMProvider:
    """Resolve and validate the configured LLM provider, then return an instance."""
    provider = settings.llm_provider

    api_key_map = {
        "anthropic": settings.anthropic_api_key,
        "openai":    settings.openai_api_key,
        "minimax":   settings.minimax_api_key,
    }
    api_key = api_key_map[provider]
    if not api_key:
        env_var = _PROVIDER_KEY_ENV[provider]
        raise ValueError(
            f"Required environment variable '{env_var}' is not set. "
            f"Set it to use LLM_PROVIDER={provider}."
        )

    if provider == "anthropic":
        return AnthropicProvider(api_key=api_key, model=settings.llm_model)
    if provider == "openai":
        return OpenAIProvider(api_key=api_key, model=settings.llm_model)
    # minimax
    return MiniMaxProvider(api_key=api_key, model=settings.llm_model)
