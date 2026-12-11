"""LLM providers. The agent depends only on the `LLM` protocol in base.py."""

from __future__ import annotations

from app.config import get_settings
from app.llm.base import LLM


def get_llm() -> LLM:
    s = get_settings()
    if s.llm_provider == "offline":
        from app.llm.fake import FakeLLM

        return FakeLLM()
    if s.llm_provider == "nvidia":
        from app.llm.nvidia_llm import NvidiaLLM

        return NvidiaLLM(s.model_id, s.model_api_key, s.model_base_url, s.model_max_tokens, s.model_calls_per_minute)
    from app.llm.anthropic_llm import AnthropicLLM

    return AnthropicLLM(s.model_id, s.model_api_key, s.model_effort, s.model_max_tokens)
