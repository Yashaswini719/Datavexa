"""HTTP middleware + resource limiters (Task 6.3, hardened).

Pure-ASGI middlewares (no BaseHTTPMiddleware) so request-body bounding and the
X-Request-Id header work uniformly across normal responses, error responses,
and CORS preflight:

  * RequestIdMiddleware (OUTERMOST) — generates a request id, stores it on
    ``scope["state"]["request_id"]`` (Starlette ``request.state`` reads this),
    and adds ``X-Request-Id`` to EVERY response (incl. CORS preflight, 413, 429).
  * CORSMiddleware (Starlette) — adds CORS headers; inner to request id so
    preflight still receives X-Request-Id.
  * RateLimitMiddleware   — per-IP in-memory token bucket; over-limit -> 429.
  * RequestSizeMiddleware (INNERMOST) — bounds the request BODY by actually
    reading it (handles missing Content-Length and chunked transfers), not just
    the header. Oversized -> 413 with the standard error envelope + request id.
  * ConcurrencyLimiter    — non-blocking counter bounding concurrent pipeline
    executions (acquired/released in the route around the full orchestrator run,
    including LLM generation and the final-answer call).

Rate limiter is in-memory and PROCESS-LOCAL — not suitable as the sole defense
for a multi-instance public deployment; replace with a shared store (Redis).
The ConcurrencyLimiter is a distinct object from the executor's own semaphore
(Task 3); the same non-reentrant semaphore is never acquired twice.
"""
from __future__ import annotations

import json
import time

from app.core.logging import new_request_id


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _rid(scope) -> str:
    state = scope.get("state")
    if isinstance(state, dict):
        return state.get("request_id", "-")
    return "-"


def _content_length(scope) -> int | None:
    for key, value in scope.get("headers", []):
        if key == b"content-length":
            try:
                return int(value)
            except ValueError:
                return None
    return None


def _error_payload(code: str, message: str, rid: str) -> dict:
    return {"error": {"code": code, "message": message, "request_id": rid}}


async def _send_json(send, status_code: int, payload: dict, extra_headers=None) -> None:
    body = json.dumps(payload).encode("utf-8")
    headers = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode("ascii")),
    ]
    if extra_headers:
        headers.extend(extra_headers)
    await send({"type": "http.response.start", "status": status_code, "headers": headers})
    await send({"type": "http.response.body", "body": body})


# ---------------------------------------------------------------------------
# Request id (outermost)
# ---------------------------------------------------------------------------
class RequestIdMiddleware:
    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        rid = new_request_id()
        scope.setdefault("state", {})["request_id"] = rid

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                headers = message.get("headers", [])
                if not any(k.lower() == b"x-request-id" for k, _ in headers):
                    headers = list(headers) + [(b"X-Request-Id", rid.encode("ascii"))]
                    message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_wrapper)


# ---------------------------------------------------------------------------
# Rate limiting (pure ASGI; in-memory token bucket)
# ---------------------------------------------------------------------------
class RateLimitMiddleware:
    def __init__(self, app, limiter, path: str = "/api/v1/query") -> None:
        self.app = app
        self._limiter = limiter
        self._path = path

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http" or scope.get("path") != self._path:
            await self.app(scope, receive, send)
            return
        client = scope.get("client")
        ip = client[0] if client else "unknown"
        if not self._limiter.allow(ip):
            rid = _rid(scope)
            await _send_json(
                send, 429, _error_payload("rate_limited", "Too many requests. Please retry shortly.", rid),
                extra_headers=[(b"X-Request-Id", rid.encode("ascii"))],
            )
            return
        await self.app(scope, receive, send)


# ---------------------------------------------------------------------------
# Request body size bounding (pure ASGI; handles missing CL / chunked)
# ---------------------------------------------------------------------------
class RequestSizeMiddleware:
    def __init__(self, app, max_bytes: int = 8192, path: str = "/api/v1/query") -> None:
        self.app = app
        self._max = int(max_bytes)
        self._path = path

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http" or scope.get("path") != self._path:
            await self.app(scope, receive, send)
            return

        rid = _rid(scope)

        # Fast path: explicit Content-Length already exceeds the limit.
        cl = _content_length(scope)
        if cl is not None and cl > self._max:
            await self._reject(send, rid)
            return

        # Bounded read of the actual body (handles chunked / missing CL).
        body = bytearray()
        while True:
            message = await receive()
            mtype = message.get("type")
            if mtype == "http.disconnect":
                return
            if mtype != "http.request":
                continue
            body += message.get("body", b"")
            if len(body) > self._max:
                await self._reject(send, rid)
                return
            if not message.get("more_body", False):
                break

        body_bytes = bytes(body)
        done = {"v": False}

        async def replay_receive():
            if not done["v"]:
                done["v"] = True
                return {"type": "http.request", "body": body_bytes, "more_body": False}
            return {"type": "http.request", "body": b"", "more_body": False}

        await self.app(scope, replay_receive, send)

    async def _reject(self, send, rid: str) -> None:
        await _send_json(
            send, 413, _error_payload("request_too_large", "The request body is too large.", rid),
            extra_headers=[(b"X-Request-Id", rid.encode("ascii"))],
        )


# ---------------------------------------------------------------------------
# Limiters
# ---------------------------------------------------------------------------
class InMemoryRateLimiter:
    """Per-IP token bucket. Process-local; not for multi-instance production."""

    def __init__(self, rpm: int, burst: int) -> None:
        self._rate = (rpm / 60.0) if rpm and rpm > 0 else 0.0
        self._burst = int(burst)
        self._buckets: dict[str, list[float]] = {}

    def allow(self, ip: str) -> bool:
        if self._rate == 0.0:
            return True  # rate limiting disabled (RATE_LIMIT_RPM <= 0)
        now = time.monotonic()
        bucket = self._buckets.get(ip)
        if bucket is None:
            bucket = [float(self._burst), now]
            self._buckets[ip] = bucket
        tokens, last = bucket
        tokens = min(self._burst, tokens + (now - last) * self._rate)
        if tokens >= 1.0:
            bucket[0] = tokens - 1.0
            bucket[1] = now
            return True
        bucket[0] = tokens
        bucket[1] = now
        return False


class ConcurrencyLimiter:
    """Non-blocking counter bounding concurrent pipeline executions."""

    def __init__(self, max_concurrent: int) -> None:
        self._max = int(max_concurrent)
        self._inuse = 0

    def try_acquire(self) -> bool:
        if self._inuse < self._max:
            self._inuse += 1
            return True
        return False

    def release(self) -> None:
        if self._inuse > 0:
            self._inuse -= 1
