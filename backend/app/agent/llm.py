"""Talks to LLMs through the OpenAI-compatible API that both Gemini and Groq
offer, so one client library works for both.

FallbackLLM tries Gemini first. If it fails (limit reached, timeout, bad key),
it moves to Groq and STAYS on Groq for the rest of that turn. The next turn
starts with Gemini again."""
import json
import time
from dataclasses import dataclass, field
from functools import lru_cache

import httpx
import openai
from openai import OpenAI

from app.config import settings

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
GROQ_BASE_URL = "https://api.groq.com/openai/v1"


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict
    raw: dict  # exactly as the provider sent it (keeps Gemini's thought signature)


@dataclass
class LLMReply:
    text: str
    tool_calls: list[ToolCall]
    provider: str
    input_tokens: int
    output_tokens: int
    latency_ms: int
    assistant_message: dict          # what we send back in the next call of this turn
    fell_back_from: list[str] = field(default_factory=list)


class LLMUnavailable(Exception):
    """Every configured provider failed."""


class Provider:
    def __init__(self, name: str, base_url: str, api_key: str, model: str,
                 timeout: float = 30.0, http_client: httpx.Client | None = None):
        self.name = name
        self.model = model
        # max_retries=0: on a limit error we switch provider at once instead of waiting.
        self.client = OpenAI(base_url=base_url, api_key=api_key, timeout=timeout,
                             max_retries=0, http_client=http_client)

    def complete(self, messages: list[dict], tools: list[dict] | None) -> LLMReply:
        start = time.monotonic()
        extra = {"tools": tools, "tool_choice": "auto"} if tools else {}
        response = self.client.chat.completions.create(model=self.model, messages=messages, **extra)
        message = response.choices[0].message

        calls, raw_calls = [], []
        for i, tc in enumerate(message.tool_calls or []):
            raw = tc.model_dump(exclude_none=True)   # keeps unknown fields like extra_content
            raw["id"] = raw.get("id") or f"call_{i}"
            raw["type"] = "function"
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}
            calls.append(ToolCall(raw["id"], tc.function.name, args if isinstance(args, dict) else {}, raw))
            raw_calls.append(raw)

        assistant = {"role": "assistant", "content": message.content or ""}
        if raw_calls:
            assistant["tool_calls"] = raw_calls
        usage = response.usage
        return LLMReply(
            text=message.content or "",
            tool_calls=calls,
            provider=self.name,
            input_tokens=getattr(usage, "prompt_tokens", 0) or 0,
            output_tokens=getattr(usage, "completion_tokens", 0) or 0,
            latency_ms=int((time.monotonic() - start) * 1000),
            assistant_message=assistant,
        )


def _clean_for(provider_name: str, messages: list[dict]) -> list[dict]:
    """Gemini adds 'extra_content' (its thought signature) to tool calls. Gemini
    needs it back; other providers may reject the unknown field, so strip it."""
    if provider_name == "gemini":
        return messages
    cleaned = []
    for m in messages:
        if m.get("tool_calls"):
            m = {**m, "tool_calls": [{k: v for k, v in tc.items() if k != "extra_content"}
                                     for tc in m["tool_calls"]]}
        cleaned.append(m)
    return cleaned


class FallbackLLM:
    def __init__(self, providers: list[Provider]):
        self.providers = providers
        self._current = 0

    def new_turn(self) -> None:
        self._current = 0  # every turn tries the main provider first

    def complete(self, messages: list[dict], tools: list[dict] | None) -> LLMReply:
        failed: list[str] = []
        for index in range(self._current, len(self.providers)):
            provider = self.providers[index]
            try:
                reply = provider.complete(_clean_for(provider.name, messages), tools)
            except openai.OpenAIError as e:   # limit, timeout, bad key, bad model name...
                failed.append(f"{provider.name} ({type(e).__name__})")
                continue
            self._current = index            # stick to this provider for the rest of the turn
            reply.fell_back_from = failed
            return reply
        raise LLMUnavailable(", ".join(failed) or "no LLM is configured")


@lru_cache
def _providers() -> tuple[Provider, ...]:
    """Created once and shared: Gemini first, Groq second. No key = skipped."""
    providers = []
    if settings.gemini_api_key and settings.gemini_model:
        providers.append(Provider("gemini", GEMINI_BASE_URL, settings.gemini_api_key,
                                  settings.gemini_model, settings.llm_timeout_seconds))
    if settings.groq_api_key and settings.groq_model:
        providers.append(Provider("groq", GROQ_BASE_URL, settings.groq_api_key,
                                  settings.groq_model, settings.llm_timeout_seconds))
    return tuple(providers)


def build_llm() -> FallbackLLM:
    """A fresh FallbackLLM per chat turn, so two users' turns never share
    'which provider are we on'. The connections underneath are shared."""
    return FallbackLLM(list(_providers()))