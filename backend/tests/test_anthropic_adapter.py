"""Task 4.4 — Anthropic adapter (httpx, mocked via respx; no live calls)."""
from __future__ import annotations

import json

import httpx
import pytest
import respx

from app.core.errors import LLMError, LLMParseError
from app.llm.anthropic_adapter import AnthropicAdapter

BASE = "https://api.anthropic.com"
URL = f"{BASE}/v1/messages"


def _ok(text="answer", stop="end_turn"):
    return httpx.Response(200, json={"content": [{"type": "text", "text": text}], "stop_reason": stop, "usage": {"input_tokens": 3, "output_tokens": 4}})


@pytest.mark.asyncio
async def test_success_returns_text():
    with respx.mock:
        respx.post(URL).mock(return_value=_ok("hi there"))
        adapter = AnthropicAdapter(api_key="ant-key", base_url=BASE, model="claude-3-5")
        resp = await adapter.generate([{"role": "user", "content": "hi"}])
        await adapter.aclose()
    assert resp.content == "hi there"
    assert resp.finish_reason == "end_turn"
    assert resp.usage["output_tokens"] == 4


@pytest.mark.asyncio
async def test_system_prompt_extracted_and_messages_filtered():
    with respx.mock:
        route = respx.post(URL).mock(return_value=_ok())
        adapter = AnthropicAdapter(api_key="ant-key", base_url=BASE, model="m")
        await adapter.generate([
            {"role": "system", "content": "You are an assistant."},
            {"role": "user", "content": "hello"},
        ])
        body = json.loads(route.calls.last.request.content)
        await adapter.aclose()
    assert body["system"] == "You are an assistant."
    assert [m["role"] for m in body["messages"]] == ["user"]


@pytest.mark.asyncio
async def test_max_tokens_required_and_default_applied():
    with respx.mock:
        route = respx.post(URL).mock(return_value=_ok())
        adapter = AnthropicAdapter(api_key="ant-key", base_url=BASE, model="m", max_tokens=0)
        await adapter.generate([{"role": "user", "content": "hi"}])
        body = json.loads(route.calls.last.request.content)
        await adapter.aclose()
    assert body["max_tokens"] == 1024  # default when config is 0


@pytest.mark.asyncio
async def test_max_tokens_overridable_per_call():
    with respx.mock:
        route = respx.post(URL).mock(return_value=_ok())
        adapter = AnthropicAdapter(api_key="ant-key", base_url=BASE, model="m", max_tokens=256)
        await adapter.generate([{"role": "user", "content": "hi"}], max_tokens=100)
        body = json.loads(route.calls.last.request.content)
        await adapter.aclose()
    assert body["max_tokens"] == 100


@pytest.mark.asyncio
async def test_malformed_response_raises_parse_error():
    with respx.mock:
        respx.post(URL).mock(return_value=httpx.Response(200, text="garbage"))
        adapter = AnthropicAdapter(api_key="ant-key", base_url=BASE, model="m")
        with pytest.raises(LLMParseError):
            await adapter.generate([{"role": "user", "content": "hi"}])
        await adapter.aclose()


@pytest.mark.asyncio
async def test_empty_content_raises_parse_error():
    with respx.mock:
        respx.post(URL).mock(return_value=httpx.Response(200, json={"content": []}))
        adapter = AnthropicAdapter(api_key="ant-key", base_url=BASE, model="m")
        with pytest.raises(LLMParseError):
            await adapter.generate([{"role": "user", "content": "hi"}])
        await adapter.aclose()


@pytest.mark.asyncio
async def test_timeout_and_errors_map_to_llm_error_without_leaking_key():
    secret = "ant-SECRET-xyz"
    with respx.mock:
        respx.post(URL).mock(side_effect=httpx.TimeoutException("timed out"))
        adapter = AnthropicAdapter(api_key=secret, base_url=BASE, model="m")
        with pytest.raises(LLMError) as exc:
            await adapter.generate([{"role": "user", "content": "hi"}], timeout=0.1)
        await adapter.aclose()
    assert secret not in str(exc.value)
    assert "timed out" in str(exc.value).lower()


@pytest.mark.asyncio
async def test_auth_and_rate_limit_errors():
    with respx.mock:
        respx.post(URL).mock(return_value=httpx.Response(401, json={"error": "bad"}))
        adapter = AnthropicAdapter(api_key="ant-key", base_url=BASE, model="m")
        with pytest.raises(LLMError):
            await adapter.generate([{"role": "user", "content": "hi"}])
        await adapter.aclose()

    with respx.mock:
        respx.post(URL).mock(return_value=httpx.Response(429, json={"error": "slow down"}))
        adapter = AnthropicAdapter(api_key="ant-key", base_url=BASE, model="m")
        with pytest.raises(LLMError) as exc:
            await adapter.generate([{"role": "user", "content": "hi"}])
        await adapter.aclose()
    assert "busy" in str(exc.value).lower() or "retry" in str(exc.value).lower()
