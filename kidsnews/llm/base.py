from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass
class LLMResponse:
    """Normalised response returned by every provider adapter."""
    text: str                   # raw text content (used when no tool is called)
    tool_calls: list[dict]      # [{"name": "tool_name", "input": {...}}]
    model: str                  # model identifier used for the request
    usage: dict                 # {"input_tokens": N, "output_tokens": N}


class LLMProvider(ABC):
    """Abstract base class for LLM provider adapters."""

    @abstractmethod
    def complete(
        self,
        system: str,
        messages: list[dict],           # [{"role": "user"|"assistant", "content": "..."}]
        tools: list[dict] | None = None, # Anthropic-format tool schemas
        temperature: float = 0.3,
        max_tokens: int = 4096,
    ) -> LLMResponse: ...
