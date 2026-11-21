"""OpenAI-compatible LLM adapter (Task 4.3).

Talks to any OpenAI-compatible ``/chat/completions`` endpoint (OpenAI itself,
or local OpenAI-compatible servers such as LM Studio / Ollama). Uses
``httpx.AsyncClient``. Construction makes no network call; the client is
created lazily on the first ``generate`` so it binds to the running loop.

All failures map to ``LLMError`` / ``LLMParseError`` with generic messages;
HTTP status is logged but the API key and request headers are never logged.
"""
from __future__ import annotations

import httpx

from app.core.errors import LLMError, LLMParseError
from app.core.logging import get_logger
from app.llm.base import LLMResponse, Message


class OpenAICompatibleAdapter:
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
        self._log = get_logger("llm.openai")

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
        body: dict = {"model": self._model, "messages": messages, "temperature": temperature}
        mt = max_tokens if max_tokens is not None else (self._max_tokens or None)
        if mt:
            body["max_tokens"] = mt

        headers = {"Authorization": f"Bearer {self._key}", "Content-Type": "application/json"}
        url = f"{self._base}/chat/completions"
        try:
            resp = await client.post(url, json=body, headers=headers, timeout=request_timeout)
        except httpx.TimeoutException:
            raise LLMError("The AI service timed out. Please retry.") from None
        except httpx.HTTPError as exc:
            self._log.error("openai_network_error", extra={"fields": {"err": type(exc).__name__}})
            raise LLMError("The AI service could not be reached.") from None

        return self._handle(resp)

    def _handle(self, resp: httpx.Response) -> LLMResponse:
        status = resp.status_code
        if status == 200:
            try:
                data = resp.json()
            except Exception:
                raise LLMParseError("The AI service returned a malformed response.") from None
            choices = data.get("choices") or []
            if not choices or not isinstance(choices[0], dict) or "message" not in choices[0]:
                raise LLMParseError("The AI service returned no completions.")
            content = choices[0]["message"].get("content")
            if content is None:
                raise LLMParseError("The AI service returned empty content.")
            return LLMResponse(
                content=content,
                finish_reason=choices[0].get("finish_reason"),
                usage=data.get("usage"),
            )

        self._log.error("openai_http_error", extra={"fields": {"status": status}})
        if status in (401, 403):
            raise LLMError("The AI service rejected the request (authentication failed).")
        if status == 429:
            raise LLMError("The AI service is busy. Please retry shortly.")
        if 500 <= status < 600:
            raise LLMError("The AI service is unavailable.")
        raise LLMError("The AI service returned an unexpected response.")
