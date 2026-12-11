"""NVIDIA NIM (build.nvidia.com) through its OpenAI-compatible chat completions endpoint.

The agent speaks one internal message format (Anthropic-style content blocks: text, tool_use,
tool_result). This adapter translates it in both directions, so nodes, the retrieval loop and the
evals do not know which provider is in use.

- structured steps send a strict `json_schema` response_format, then validate with Pydantic; one
  repair attempt is made when the reply does not validate
- tool turns use `tool_choice: auto`
- the free tier is limited per minute, so calls are spaced by a process-wide throttle, and 429 /
  5xx / timeouts are retried with backoff
Like AnthropicLLM, the client holds only the model API key: no network, email or ticket tools (G9).
"""

from __future__ import annotations

import json
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any

import httpx
from pydantic import ValidationError

from app.llm.base import LLMRefusal, LLMUsage, T

RETRY_STATUS = {408, 429, 500, 502, 503, 504}
_THINK = re.compile(r"<think>.*?</think>", re.S)


@dataclass
class Block:
    """One content block, with the attributes the retrieval loop reads."""

    type: str
    text: str = ""
    id: str = ""
    name: str = ""
    input: dict[str, Any] = field(default_factory=dict)


@dataclass
class ToolTurn:
    content: list[Block]
    stop_reason: str


class _Throttle:
    """Space calls evenly so the process stays under `per_minute`."""

    def __init__(self, per_minute: int) -> None:
        self.interval = 60.0 / max(1, per_minute)
        self.lock = threading.Lock()
        self.next_at = 0.0

    def wait(self) -> None:
        with self.lock:
            now = time.monotonic()
            at = max(now, self.next_at)
            self.next_at = at + self.interval
        time.sleep(max(0.0, at - now))


def to_chat_messages(system: str, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Internal content blocks → chat-completions messages."""
    out: list[dict[str, Any]] = [{"role": "system", "content": system}]
    for m in messages:
        content = m["content"]
        if isinstance(content, str):
            out.append({"role": m["role"], "content": content})
        elif m["role"] == "assistant":
            msg: dict[str, Any] = {"role": "assistant", "content": "".join(b.text for b in content if b.type == "text") or None}
            calls = [{"id": b.id, "type": "function", "function": {"name": b.name, "arguments": json.dumps(b.input)}}
                     for b in content if b.type == "tool_use"]
            if calls:
                msg["tool_calls"] = calls
            elif msg["content"] is None:
                msg["content"] = ""
            out.append(msg)
        else:
            for b in content:
                if b["type"] == "tool_result":
                    out.append({"role": "tool", "tool_call_id": b["tool_use_id"], "content": b["content"]})
                else:
                    out.append({"role": "user", "content": b["text"]})
    return out


def _json_text(content: str) -> str:
    text = _THINK.sub("", content or "").strip()
    start, end = text.find("{"), text.rfind("}")
    return text[start:end + 1] if start >= 0 and end > start else text


class NvidiaLLM:
    def __init__(self, model_id: str, api_key: str, base_url: str, max_tokens: int = 8000, per_minute: int = 35,
                 transport: httpx.BaseTransport | None = None, max_attempts: int = 6, backoff_s: float = 2.0) -> None:
        if not api_key:
            raise RuntimeError("MODEL_API_KEY is not set. Add it to .env (or set LLM_PROVIDER=offline for a no-key dry run).")
        self.model_id = model_id
        self.max_tokens = max_tokens
        self.max_attempts = max_attempts
        self.backoff_s = backoff_s
        self.throttle = _Throttle(per_minute)
        self.client = httpx.Client(base_url=base_url.rstrip("/"), headers={"Authorization": f"Bearer {api_key}"},
                                   timeout=90.0, transport=transport)

    def _chat(self, messages: list[dict[str, Any]], **extra: Any) -> tuple[dict[str, Any], LLMUsage]:
        body = {"model": self.model_id, "messages": messages, "max_tokens": self.max_tokens, "temperature": 0, **extra}
        error = "no attempt made"
        for attempt in range(self.max_attempts):
            if attempt:
                time.sleep(min(self.backoff_s * 2 ** (attempt - 1), 30.0))
            self.throttle.wait()
            try:
                r = self.client.post("/chat/completions", json=body)
            except httpx.TransportError as exc:
                error = type(exc).__name__
                continue
            if r.status_code in RETRY_STATUS:
                error = f"HTTP {r.status_code}"
                continue
            if r.status_code != 200:
                raise RuntimeError(f"NVIDIA NIM returned HTTP {r.status_code}: {r.text[:200]}")
            data = r.json()
            u = data.get("usage") or {}
            choice = data["choices"][0]
            if choice.get("finish_reason") == "content_filter":
                raise LLMRefusal("the provider's content filter stopped the reply")
            return choice, LLMUsage(input_tokens=u.get("prompt_tokens") or 0, output_tokens=u.get("completion_tokens") or 0)
        raise RuntimeError(f"NVIDIA NIM unavailable after {self.max_attempts} attempts ({error})")

    def parse(self, *, system: str, messages: list[dict[str, Any]], schema: type[T], effort: str | None = None) -> tuple[T, LLMUsage]:
        json_schema = schema.model_json_schema()
        chat = to_chat_messages(f"{system}\n\nReply with one JSON object that matches this JSON schema:\n{json.dumps(json_schema)}", messages)
        fmt = {"type": "json_schema", "json_schema": {"name": schema.__name__, "schema": json_schema, "strict": True}}
        total = LLMUsage()
        problem = ""
        for _ in range(2):
            choice, usage = self._chat(chat, response_format=fmt)
            total.input_tokens += usage.input_tokens
            total.output_tokens += usage.output_tokens
            content = choice["message"].get("content") or ""
            try:
                return schema.model_validate_json(_json_text(content)), total
            except ValidationError as exc:
                problem = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:5])
                chat = [*chat, {"role": "assistant", "content": content},
                        {"role": "user", "content": f"That reply did not match the schema ({problem}). Send only the corrected JSON object."}]
        raise RuntimeError(f"no valid structured output for {schema.__name__}: {problem}")

    def tool_turn(self, *, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]], effort: str | None = None) -> tuple[Any, LLMUsage]:
        fns = [{"type": "function", "function": {"name": t["name"], "description": t["description"], "parameters": t["input_schema"]}} for t in tools]
        required = {t["name"]: set(t["input_schema"]["required"]) for t in tools}
        choice, usage = self._chat(to_chat_messages(system, messages), tools=fns, tool_choice="auto")
        msg = choice["message"]
        blocks = [Block("text", text=_THINK.sub("", msg["content"]).strip())] if msg.get("content") else []
        for i, call in enumerate(msg.get("tool_calls") or []):
            name = call["function"]["name"]
            try:
                args = json.loads(call["function"].get("arguments") or "{}")
            except json.JSONDecodeError:
                continue
            # the server does not guarantee the schema: keep only calls the handlers can accept
            if name in required and isinstance(args, dict) and set(args) == required[name]:
                blocks.append(Block("tool_use", id=call.get("id") or f"call_{i}", name=name, input=args))
        return ToolTurn(blocks, choice.get("finish_reason") or ""), usage
