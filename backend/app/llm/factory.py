"""Provider factory (Task 4.5).

Selects an adapter from ``LLM_PROVIDER``. Defaults to the mock provider when
no real provider is configured. A real provider with missing credentials is a
configuration error and raises ``LLMError`` — it never silently falls back to
the mock. The factory performs no network calls: it only constructs adapters.
"""
from __future__ import annotations

from app.config import Settings
from app.core.errors import LLMError
from app.llm.anthropic_adapter import AnthropicAdapter
from app.llm.base import LLMAdapter
from app.llm.mock_adapter import MockLLMAdapter
from app.llm.openai_adapter import OpenAICompatibleAdapter

OPENAI_DEFAULT_BASE_URL = "https://api.openai.com/v1"
ANTHROPIC_DEFAULT_BASE_URL = "https://api.anthropic.com"
XAI_DEFAULT_BASE_URL = "https://api.x.ai/v1"


def get_adapter(settings: Settings) -> LLMAdapter:
    provider = (settings.LLM_PROVIDER or "mock").strip().lower()

    if provider == "mock":
        return MockLLMAdapter()

    if provider == "openai":
        if not settings.LLM_API_KEY:
            raise LLMError("LLM_PROVIDER=openai requires LLM_API_KEY to be set.")
        if not settings.LLM_MODEL:
            raise LLMError("LLM_PROVIDER=openai requires LLM_MODEL to be set.")
        return OpenAICompatibleAdapter(
            api_key=settings.LLM_API_KEY,
            base_url=settings.LLM_BASE_URL or OPENAI_DEFAULT_BASE_URL,
            model=settings.LLM_MODEL,
            timeout=settings.LLM_REQUEST_TIMEOUT_S,
            max_tokens=settings.LLM_MAX_TOKENS_PER_REQUEST,
        )

    if provider == "anthropic":
        if not settings.LLM_API_KEY:
            raise LLMError("LLM_PROVIDER=anthropic requires LLM_API_KEY to be set.")
        if not settings.LLM_MODEL:
            raise LLMError("LLM_PROVIDER=anthropic requires LLM_MODEL to be set.")
        return AnthropicAdapter(
            api_key=settings.LLM_API_KEY,
            base_url=settings.LLM_BASE_URL or ANTHROPIC_DEFAULT_BASE_URL,
            model=settings.LLM_MODEL,
            timeout=settings.LLM_REQUEST_TIMEOUT_S,
            max_tokens=settings.LLM_MAX_TOKENS_PER_REQUEST,
        )

    if provider == "grok":
        if not settings.LLM_API_KEY:
            raise LLMError("LLM_PROVIDER=grok requires LLM_API_KEY to be set.")
        if not settings.LLM_MODEL:
            raise LLMError("LLM_PROVIDER=grok requires LLM_MODEL to be set.")
        return OpenAICompatibleAdapter(
            api_key=settings.LLM_API_KEY,
            base_url=settings.LLM_BASE_URL or XAI_DEFAULT_BASE_URL,
            model=settings.LLM_MODEL,
            timeout=settings.LLM_REQUEST_TIMEOUT_S,
            max_tokens=settings.LLM_MAX_TOKENS_PER_REQUEST,
        )

    raise LLMError(f"Unknown LLM_PROVIDER: {provider!r}. Use one of: mock, openai, anthropic, grok.")
