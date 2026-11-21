"""Task 4.3 — OpenAI-compatible adapter (httpx, mocked via respx; no live calls)."""
from __future__ import annotations

import json

import httpx
import pytest
import respx

from app.core.errors import LLMError, LLMParseError
from app.llm.openai_adapter import OpenAICompatibleAdapter

BASE = "https://api.openai.com/v1"
URL = f"{BASE}/chat/completions"


def _ok(content="hello", finish="stop"):
    return httpx.Response(200, json={"choices": [{"message": {"content": content}, "finish_reason": finish}], "usage": {"prompt_tokens": 1, "completion_tokens": 2}})


@pytest.mark.asyncio
async def test_success_returns_content_and_usage():
    with respx.mock:
        respx.post(URL).mock(return_value=_ok("answer"))
        adapter = OpenAICompatibleAdapter(api_key="sk-test", base_url=BASE, model="gpt-4o-mini")
        resp = await adapter.generate([{"role": "user", "content": "hi"}])
        await adapter.aclose()
    assert resp.content == "answer"
    assert resp.finish_reason == "stop"
    assert resp.usage["completion_tokens"] == 2


@pytest.mark.asyncio
async def test_max_tokens_sent_in_request_and_overridable_per_call():
    with respx.mock:
        route = respx.post(URL).mock(return_value=_ok())
        adapter = OpenAICompatibleAdapter(api_key="sk-test", base_url=BASE, model="m", max_tokens=128)
        await adapter.generate([{"role": "user", "content": "hi"}], max_tokens=64)
        body = json.loads(route.calls.last.request.content)
        await adapter.aclose()
    assert body["max_tokens"] == 64  # per-call overrides config


@pytest.mark.asyncio
async def test_max_tokens_omitted_when_unlimited():
    with respx.mock:
        route = respx.post(URL).mock(return_value=_ok())
        adapter = OpenAICompatibleAdapter(api_key="sk-test", base_url=BASE, model="m", max_tokens=0)
        await adapter.generate([{"role": "user", "content": "hi"}])
        body = json.loads(route.calls.last.request.content)
        await adapter.aclose()
    assert "max_tokens" not in body


@pytest.mark.asyncio
async def test_malformed_json_raises_parse_error():
    with respx.mock:
        respx.post(URL).mock(return_value=httpx.Response(200, text="not-json"))
        adapter = OpenAICompatibleAdapter(api_key="sk-test", base_url=BASE, model="m")
        with pytest.raises(LLMParseError):
            await adapter.generate([{"role": "user", "content": "hi"}])
        await adapter.aclose()


@pytest.mark.asyncio
async def test_missing_choices_raises_parse_error():
    with respx.mock:
        respx.post(URL).mock(return_value=httpx.Response(200, json={"choices": []}))
        adapter = OpenAICompatibleAdapter(api_key="sk-test", base_url=BASE, model="m")
        with pytest.raises(LLMParseError):
            await adapter.generate([{"role": "user", "content": "hi"}])
        await adapter.aclose()


@pytest.mark.asyncio
async def test_timeout_raises_llm_error():
    with respx.mock:
        respx.post(URL).mock(side_effect=httpx.TimeoutException("timed out"))
        adapter = OpenAICompatibleAdapter(api_key="sk-test", base_url=BASE, model="m")
        with pytest.raises(LLMError) as exc:
            await adapter.generate([{"role": "user", "content": "hi"}], timeout=0.1)
        await adapter.aclose()
    assert "timed out" in str(exc.value).lower()


@pytest.mark.asyncio
async def test_auth_error_raises_llm_error_without_leaking_key():
    secret = "sk-SECRET-123456"
    with respx.mock:
        respx.post(URL).mock(return_value=httpx.Response(401, json={"error": "bad key"}))
        adapter = OpenAICompatibleAdapter(api_key=secret, base_url=BASE, model="m")
        with pytest.raises(LLMError) as exc:
            await adapter.generate([{"role": "user", "content": "hi"}])
        await adapter.aclose()
    assert secret not in str(exc.value)


@pytest.mark.asyncio
async def test_rate_limit_raises_llm_error():
    with respx.mock:
        respx.post(URL).mock(return_value=httpx.Response(429, json={"error": "rate limit"}))
        adapter = OpenAICompatibleAdapter(api_key="sk-test", base_url=BASE, model="m")
        with pytest.raises(LLMError) as exc:
            await adapter.generate([{"role": "user", "content": "hi"}])
        await adapter.aclose()
    assert "busy" in str(exc.value).lower() or "retry" in str(exc.value).lower()


@pytest.mark.asyncio
async def test_upstream_5xx_raises_llm_error():
    with respx.mock:
        respx.post(URL).mock(return_value=httpx.Response(503, text="upstream down"))
        adapter = OpenAICompatibleAdapter(api_key="sk-test", base_url=BASE, model="m")
        with pytest.raises(LLMError):
            await adapter.generate([{"role": "user", "content": "hi"}])
        await adapter.aclose()


@pytest.mark.asyncio
async def test_authorization_header_is_sent_to_provider():
    with respx.mock:
        route = respx.post(URL).mock(return_value=_ok())
        adapter = OpenAICompatibleAdapter(api_key="sk-test", base_url=BASE, model="m")
        await adapter.generate([{"role": "user", "content": "hi"}])
        req = route.calls.last.request
        await adapter.aclose()
    assert req.headers["Authorization"] == "Bearer sk-test"


# ---------------------------------------------------------------------------
# Grok (xAI) endpoint — same OpenAI-compatible adapter, different base URL
# ---------------------------------------------------------------------------
XAI_BASE = "https://api.x.ai/v1"
XAI_URL = f"{XAI_BASE}/chat/completions"


@pytest.mark.asyncio
async def test_grok_xai_success():
    with respx.mock:
        respx.post(XAI_URL).mock(return_value=httpx.Response(
            200,
            json={"choices": [{"message": {"content": "answer from grok"}, "finish_reason": "stop"}]},
        ))
        adapter = OpenAICompatibleAdapter(api_key="xai-key", base_url=XAI_BASE, model="grok-2-latest")
        resp = await adapter.generate([{"role": "user", "content": "hi"}])
        await adapter.aclose()
    assert resp.content == "answer from grok"


@pytest.mark.asyncio
async def test_grok_xai_auth_error_no_key_leak():
    secret = "xai-SECRET-key"
    with respx.mock:
        respx.post(XAI_URL).mock(return_value=httpx.Response(401, json={"error": "bad key"}))
        adapter = OpenAICompatibleAdapter(api_key=secret, base_url=XAI_BASE, model="grok-2-latest")
        with pytest.raises(LLMError) as exc:
            await adapter.generate([{"role": "user", "content": "hi"}])
        await adapter.aclose()
    assert secret not in str(exc.value)


@pytest.mark.asyncio
async def test_grok_xai_sends_bearer_auth_and_model():
    with respx.mock:
        route = respx.post(XAI_URL).mock(return_value=httpx.Response(
            200, json={"choices": [{"message": {"content": "ok"}}]},
        ))
        adapter = OpenAICompatibleAdapter(api_key="xai-key", base_url=XAI_BASE, model="grok-2-latest")
        await adapter.generate([{"role": "user", "content": "hi"}])
        req = route.calls.last.request
        body = json.loads(req.content)
        await adapter.aclose()
    assert req.headers["Authorization"] == "Bearer xai-key"
    assert body["model"] == "grok-2-latest"
