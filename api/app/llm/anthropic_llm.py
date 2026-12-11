"""Claude via the official `anthropic` Python SDK.

Model notes for claude-sonnet-5-5 (see CLAUDE.md):
- structured steps use `messages.parse(output_format=Model)` → `.parsed_output`
- forced tool_choice returns 400, so tools use `auto` + `strict: true`
- adaptive thinking stays on; cost/latency are tuned with `output_config.effort`
- sampling parameters are left at defaults (non-default values return 400)
- `stop_reason == "refusal"` raises LLMRefusal, recorded as an evidence gap
The client holds only the model API key: no network/email/ticket capability (G9).
"""

from __future__ import annotations

from typing import Any

import anthropic

from app.llm.base import LLMRefusal, LLMUsage, T


def _usage(resp: Any) -> LLMUsage:
    u = resp.usage
    return LLMUsage(
        input_tokens=getattr(u, "input_tokens", 0) or 0,
        output_tokens=getattr(u, "output_tokens", 0) or 0,
        cache_read_tokens=getattr(u, "cache_read_input_tokens", 0) or 0,
        cache_write_tokens=getattr(u, "cache_creation_input_tokens", 0) or 0,
    )


class AnthropicLLM:
    def __init__(self, model_id: str, api_key: str, default_effort: str = "medium", max_tokens: int = 8000) -> None:
        if not api_key:
            raise RuntimeError("MODEL_API_KEY is not set. Add it to .env (or set LLM_PROVIDER=offline for a no-key dry run).")
        self.model_id = model_id
        self.default_effort = default_effort
        self.max_tokens = max_tokens
        self.client = anthropic.Anthropic(api_key=api_key, timeout=120.0, max_retries=6)

    def _system(self, system: str) -> list[dict[str, Any]]:
        # stable system prompt → cacheable prefix across runs
        return [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]

    def parse(self, *, system: str, messages: list[dict[str, Any]], schema: type[T], effort: str | None = None) -> tuple[T, LLMUsage]:
        resp = self.client.messages.parse(
            model=self.model_id,
            max_tokens=self.max_tokens,
            system=self._system(system),
            messages=messages,
            output_format=schema,
            thinking={"type": "adaptive"},
            output_config={"effort": effort or self.default_effort},
        )
        usage = _usage(resp)
        if resp.stop_reason == "refusal":
            raise LLMRefusal(f"model refused the {schema.__name__} step")
        if resp.parsed_output is None:
            raise RuntimeError(f"no structured output for {schema.__name__} (stop_reason={resp.stop_reason})")
        return resp.parsed_output, usage

    def tool_turn(self, *, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]], effort: str | None = None) -> tuple[Any, LLMUsage]:
        resp = self.client.messages.create(
            model=self.model_id,
            max_tokens=self.max_tokens,
            system=self._system(system),
            messages=messages,
            tools=tools,
            tool_choice={"type": "auto"},
            thinking={"type": "adaptive"},
            output_config={"effort": effort or self.default_effort},
        )
        usage = _usage(resp)
        if resp.stop_reason == "refusal":
            raise LLMRefusal("model refused the retrieval step")
        return resp, usage
