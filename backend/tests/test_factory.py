"""Task 4.5 — provider factory selection + safe failure."""
from __future__ import annotations

import pytest

from app.config import Settings
from app.core.errors import LLMError
from app.llm.anthropic_adapter import AnthropicAdapter
from app.llm.factory import get_adapter
from app.llm.mock_adapter import MockLLMAdapter
from app.llm.openai_adapter import OpenAICompatibleAdapter


def _settings(**over) -> Settings:
    return Settings(**over)


@pytest.mark.asyncio
async def test_defaults_to_mock():
    adapter = get_adapter(_settings())
    assert isinstance(adapter, MockLLMAdapter)


@pytest.mark.asyncio
async def test_explicit_mock_provider():
    adapter = get_adapter(_settings(LLM_PROVIDER="mock"))
    assert isinstance(adapter, MockLLMAdapter)


@pytest.mark.asyncio
async def test_openai_provider_with_credentials():
    adapter = get_adapter(_settings(LLM_PROVIDER="openai", LLM_API_KEY="sk-x", LLM_MODEL="gpt-4o-mini"))
    assert isinstance(adapter, OpenAICompatibleAdapter)
    assert adapter._base == "https://api.openai.com/v1"


@pytest.mark.asyncio
async def test_openai_custom_base_url():
    adapter = get_adapter(_settings(LLM_PROVIDER="openai", LLM_API_KEY="sk-x", LLM_MODEL="m", LLM_BASE_URL="http://localhost:1234/v1"))
    assert isinstance(adapter, OpenAICompatibleAdapter)
    assert adapter._base == "http://localhost:1234/v1"


@pytest.mark.asyncio
async def test_openai_without_key_raises_not_silent_mock():
    with pytest.raises(LLMError):
        get_adapter(_settings(LLM_PROVIDER="openai", LLM_MODEL="m"))  # no key


@pytest.mark.asyncio
async def test_openai_without_model_raises():
    with pytest.raises(LLMError):
        get_adapter(_settings(LLM_PROVIDER="openai", LLM_API_KEY="sk-x"))  # no model


@pytest.mark.asyncio
async def test_anthropic_provider_with_credentials():
    adapter = get_adapter(_settings(LLM_PROVIDER="anthropic", LLM_API_KEY="ant-x", LLM_MODEL="claude-3-5"))
    assert isinstance(adapter, AnthropicAdapter)


@pytest.mark.asyncio
async def test_anthropic_without_key_raises():
    with pytest.raises(LLMError):
        get_adapter(_settings(LLM_PROVIDER="anthropic", LLM_MODEL="claude-3-5"))


@pytest.mark.asyncio
async def test_unknown_provider_raises():
    with pytest.raises(LLMError):
        get_adapter(_settings(LLM_PROVIDER="acme"))


@pytest.mark.asyncio
async def test_construction_makes_no_network_calls():
    # No respx context: if construction made a network call it would fail to
    # resolve a host. Constructing a real adapter must be purely local.
    adapter = get_adapter(_settings(LLM_PROVIDER="openai", LLM_API_KEY="sk-x", LLM_MODEL="m"))
    assert isinstance(adapter, OpenAICompatibleAdapter)
    assert adapter._client is None  # lazy client -> no connection yet


# ---------------------------------------------------------------------------
# Grok (xAI) provider — reuses OpenAI-compatible adapter with xAI base URL
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_grok_provider_with_credentials():
    adapter = get_adapter(_settings(LLM_PROVIDER="grok", LLM_API_KEY="xai-x", LLM_MODEL="grok-2-latest"))
    assert isinstance(adapter, OpenAICompatibleAdapter)
    assert adapter._base == "https://api.x.ai/v1"
    assert adapter._model == "grok-2-latest"


@pytest.mark.asyncio
async def test_grok_custom_base_url():
    adapter = get_adapter(_settings(
        LLM_PROVIDER="grok", LLM_API_KEY="xai-x", LLM_MODEL="grok-2-latest",
        LLM_BASE_URL="http://localhost:1234/v1",
    ))
    assert isinstance(adapter, OpenAICompatibleAdapter)
    assert adapter._base == "http://localhost:1234/v1"


@pytest.mark.asyncio
async def test_grok_without_key_raises():
    with pytest.raises(LLMError):
        get_adapter(_settings(LLM_PROVIDER="grok", LLM_MODEL="grok-2-latest"))


@pytest.mark.asyncio
async def test_grok_without_model_raises():
    with pytest.raises(LLMError):
        get_adapter(_settings(LLM_PROVIDER="grok", LLM_API_KEY="xai-x"))


@pytest.mark.asyncio
async def test_grok_construction_makes_no_network_calls():
    # No respx context — if construction made a network call it would fail.
    adapter = get_adapter(_settings(LLM_PROVIDER="grok", LLM_API_KEY="xai-x", LLM_MODEL="grok-2-latest"))
    assert isinstance(adapter, OpenAICompatibleAdapter)
    assert adapter._client is None  # lazy client -> no connection yet
