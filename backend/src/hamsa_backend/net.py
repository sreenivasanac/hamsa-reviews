"""One JSON request helper for every upstream. Failures name the host and status only: bodies and headers may echo a key."""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

RETRY_STATUSES = frozenset({408, 429, 500, 502, 503, 504, 529})
MAX_WAIT_SECONDS = 70.0


class HttpFailure(Exception):
    def __init__(self, host: str, status: int | None) -> None:
        super().__init__(f"{host} returned HTTP {status}" if status else f"{host} did not answer")
        self.status = status


def _retry_after(response: httpx.Response) -> float | None:
    try:
        return max(0.0, float(response.headers.get("retry-after", "")))
    except ValueError:
        return None


async def request_json(
    client: httpx.AsyncClient, method: str, url: str, *, tries: int = 1, base: float = 1.0,
    timeout: float = 60.0,  # noqa: ASYNC109 - httpx enforces it, per phase of a request
    before_try: Callable[[], Awaitable[None] | None] | None = None, **kwargs: Any,
) -> Any:
    """JSON answer of one call, retried on rate limits, server errors and dropped connections.

    `before_try` runs before every attempt, so a retry is counted against caps and paced like a first call.
    """
    host = httpx.URL(url).host
    for attempt in range(tries):
        if before_try and (waiting := before_try()) is not None:
            await waiting
        wait, status = base * 2**attempt, None
        try:
            response = await client.request(method, url, timeout=timeout, **kwargs)
            status = response.status_code
            if status == 200:
                return response.json()
            if status not in RETRY_STATUSES:
                raise HttpFailure(host, status)
            wait = _retry_after(response) or wait
        except (httpx.TransportError, ValueError):  # ValueError: a 200 whose body is not JSON
            pass
        if attempt < tries - 1:
            await asyncio.sleep(min(wait, MAX_WAIT_SECONDS))
    raise HttpFailure(host, status)
