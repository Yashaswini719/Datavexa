"""LLM adapter interface (Task 4.1).

Provider-independent contract. Every adapter implements ``generate`` and
returns an ``LLMResponse``. Provider-specific failures are mapped to
``LLMError`` / ``LLMParseError`` (from app.core.errors) so callers never see
provider exception types or headers.

Standard message format: a list of ``Message`` dicts (``role`` + ``content``).
The system message MAY begin with a ``TASK: <name>`` line so adapters that
need to distinguish intent (the mock) can do so; real providers treat it as
ordinary instruction text.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, TypedDict, runtime_checkable


class Message(TypedDict):
    role: str
    content: str


@dataclass(frozen=True)
class LLMResponse:
    content: str
    finish_reason: str | None = None
    usage: dict | None = None  # e.g. {"prompt_tokens": .., "completion_tokens": ..}


@runtime_checkable
class LLMAdapter(Protocol):
    async def generate(
        self,
        messages: list[Message],
        *,
        temperature: float = 0.0,
        max_tokens: int | None = None,
        timeout: float | None = None,
    ) -> LLMResponse:
        ...


def extract_system(messages: list[Message]) -> str | None:
    for m in messages:
        if m.get("role") == "system":
            return m.get("content")
    return None


def last_user_content(messages: list[Message]) -> str:
    for m in reversed(messages):
        if m.get("role") == "user":
            return m.get("content")
    return ""
