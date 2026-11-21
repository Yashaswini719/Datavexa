"""Anthropic LLM adapter (Task 4.4).

Talks to the Anthropic Messages API (``/v1/messages``). Anthropic separates the
system prompt from the messages list, so this adapter extracts ``system``
messages and passes the rest through. ``max_tokens`` is required by the API and
defaults to ``max_tokens`` if configured, else 1024.

Credentials live only in env vars; the API key and headers are never logged.
Errors map to ``LLMError`` / ``LLMParseError`` consistently with the other
adapters. Construction makes no network call.
"""
from __future__ import annotations

import httpx

from app.core.errors import LLMError, LLMParseError
from app.core.logging import get_logger
from app.llm.base import LLMResponse, Message

ANTHROPIC_VERSION = "2023-06-01"
DEFAULT_MAX_TOKENS = 1024


class AnthropicAdapter:
    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        model: str,
        timeout: float = 30.0,
        max_tokens: int = 0,
    ) -> None:
        self._key = api_key
        self._base = base_url.rstrip("/")
        self._model = model
        self._timeout = float(timeout)
        self._max_tokens = int(max_tokens or 0)
        self._client: httpx.AsyncClient | None = None
        self._log = get_logger("llm.anthropic")

    async def _ensure_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=self._timeout)
        return self._client

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def generate(
        self,
        messages: list[Message],
        *,
        temperature: float = 0.0,
        max_tokens: int | None = None,
        timeout: float | None = None,
    ) -> LLMResponse:
        client = await self._ensure_client()
        request_timeout = timeout if timeout is not None else self._timeout

        system_parts = [m["content"] for m in messages if m.get("role") == "system"]
        convo = [
            {"role": m["role"], "content": m["content"]}
            for m in messages
            if m.get("role") in ("user", "assistant")
        ]
        mt = max_tokens if max_tokens is not None else (self._max_tokens or DEFAULT_MAX_TOKENS)

        body: dict = {
            "model": self._model,
            "messages": convo,
            "max_tokens": mt,
            "temperature": temperature,
        }
        if system_parts:
            body["system"] = "\n\n".join(system_parts)

        headers = {
            "x-api-key": self._key,
            "anthropic-version": ANTHROPIC_VERSION,
            "content-type": "application/json",
        }
        url = f"{self._base}/v1/messages"
        try:
            resp = await client.post(url, json=body, headers=headers, timeout=request_timeout)
        except httpx.TimeoutException:
            raise LLMError("The AI service timed out. Please retry.") from None
        except httpx.HTTPError as exc:
            self._log.error("anthropic_network_error", extra={"fields": {"err": type(exc).__name__}})
            raise LLMError("The AI service could not be reached.") from None

        return self._handle(resp)

    def _handle(self, resp: httpx.Response) -> LLMResponse:
        status = resp.status_code
        if status == 200:
            try:
                data = resp.json()
            except Exception:
                raise LLMParseError("The AI service returned a malformed response.") from None
            content_blocks = data.get("content") or []
            if not content_blocks:
                raise LLMParseError("The AI service returned no content.")
            text = "".join(b.get("text", "") for b in content_blocks if isinstance(b, dict) and b.get("type") == "text")
            return LLMResponse(content=text, finish_reason=data.get("stop_reason"), usage=data.get("usage"))

        self._log.error("anthropic_http_error", extra={"fields": {"status": status}})
        if status in (401, 403):
            raise LLMError("The AI service rejected the request (authentication failed).")
        if status == 429:
            raise LLMError("The AI service is busy. Please retry shortly.")
        if 500 <= status < 600:
            raise LLMError("The AI service is unavailable.")
        raise LLMError("The AI service returned an unexpected response.")
