"""LLM interface (P4). Implementations: nvidia_llm.NvidiaLLM, anthropic_llm.AnthropicLLM, fake.FakeLLM (tests)."""

from dataclasses import dataclass
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


@dataclass
class LLMUsage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0


class LLM(Protocol):
    def parse(self, *, system: str, messages: list[dict[str, Any]], schema: type[T], effort: str | None = None) -> tuple[T, LLMUsage]:
        """Structured output step. Raises LLMRefusal on stop_reason == 'refusal'."""
        ...

    def tool_turn(self, *, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]], effort: str | None = None) -> tuple[Any, LLMUsage]:
        """One Messages-API turn with tools (tool_choice auto). Returns the raw response."""
        ...


class LLMRefusal(Exception):
    """The model declined; recorded as an evidence gap."""
