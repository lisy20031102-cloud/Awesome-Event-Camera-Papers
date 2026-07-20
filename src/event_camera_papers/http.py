"""Synchronous HTTP transport with retrying, body-only response caching."""

from collections.abc import Callable, Mapping
from hashlib import sha256
from math import isfinite
from pathlib import Path
from random import uniform
from time import sleep as default_sleep
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from tenacity import RetryCallState, Retrying, retry_if_exception, stop_after_attempt


USER_AGENT = "event-camera-papers/0.1.0"
_SENSITIVE_HEADERS = frozenset({"authorization", "cookie", "proxy-authorization", "x-api-key"})
_CACHE_SAFE_HEADERS = frozenset({"accept", "accept-encoding", "connection", "user-agent"})
_DEFAULT_MAX_BACKOFF_SECONDS = 5.0


class CachedHttpClient:
    """Fetch text and JSON while caching successful public response bodies."""

    def __init__(
        self,
        client: httpx.Client,
        cache_dir: Path | str,
        *,
        timeout_seconds: float = 20,
        retries: int = 3,
        max_backoff_seconds: float = _DEFAULT_MAX_BACKOFF_SECONDS,
        sleep: Callable[[float], None] = default_sleep,
    ) -> None:
        if retries < 0:
            raise ValueError("retries must not be negative")
        if max_backoff_seconds <= 0:
            raise ValueError("max_backoff_seconds must be greater than zero")
        self._client = client
        self._cache_dir = Path(cache_dir)
        self._timeout_seconds = timeout_seconds
        self._retries = retries
        self._max_backoff_seconds = max_backoff_seconds
        self._sleep = sleep

    def get_text(self, url: str, *, headers: Mapping[str, str] | None = None) -> str:
        """Return a URL's text, retrying transient status failures when needed."""

        can_cache = self._can_cache(headers)
        cache_path = self._cache_path(url)
        if can_cache and cache_path.is_file():
            return cache_path.read_text(encoding="utf-8")

        response = self._request(url, headers=headers)
        text = response.text
        if can_cache and response.status_code == httpx.codes.OK:
            self._write_cache(cache_path, text)
        return text

    def get_json(self, url: str, *, headers: Mapping[str, str] | None = None) -> Any:
        """Return a URL's JSON body using the same retry and cache policy as text."""

        return httpx.Response(200, text=self.get_text(url, headers=headers)).json()

    def _request(self, url: str, *, headers: Mapping[str, str] | None) -> httpx.Response:
        if urlsplit(url).scheme not in {"http", "https"}:
            raise httpx.UnsupportedProtocol("URL must use http or https")
        request_headers = {"User-Agent": USER_AGENT}
        if headers is not None:
            request_headers.update(headers)

        retrying = Retrying(
            stop=stop_after_attempt(max(1, self._retries)),
            wait=self._backoff_delay,
            retry=retry_if_exception(self._is_retryable_status_error),
            reraise=True,
            sleep=self._sleep,
        )
        for attempt in retrying:
            with attempt:
                response = self._client.get(
                    url,
                    headers=request_headers,
                    timeout=self._timeout_seconds,
                )
                response.raise_for_status()
                return response
        raise AssertionError("Tenacity completed without a response")

    @staticmethod
    def _is_retryable_status_error(error: BaseException) -> bool:
        if isinstance(error, httpx.HTTPStatusError):
            return error.response.status_code in {httpx.codes.TOO_MANY_REQUESTS, *range(500, 600)}
        # Do not retry invalid URLs, protocol/configuration errors, or every
        # RequestError indiscriminately.  These transient network failures are
        # the bounded set for which replaying a GET is safe and useful.
        return isinstance(
            error,
            (
                httpx.ConnectError,
                httpx.ConnectTimeout,
                httpx.ReadTimeout,
                httpx.NetworkError,
            ),
        )

    def _cache_path(self, url: str) -> Path:
        return self._cache_dir / sha256(url.encode("utf-8")).hexdigest()

    def _can_cache(self, headers: Mapping[str, str] | None) -> bool:
        if self._client.auth is not None or self._client.event_hooks.get("request"):
            return False
        request_headers = headers or {}
        all_headers = (*self._client.headers, *request_headers)
        return all(
            header.lower() in _CACHE_SAFE_HEADERS and header.lower() not in _SENSITIVE_HEADERS
            for header in all_headers
        )

    def _backoff_delay(self, retry_state: RetryCallState) -> float:
        error = retry_state.outcome.exception() if retry_state.outcome is not None else None
        if isinstance(error, httpx.HTTPStatusError):
            retry_after = self._retry_after_seconds(error.response)
            if retry_after is not None:
                return retry_after

        maximum_delay = min(
            self._max_backoff_seconds,
            2.0 ** (retry_state.attempt_number - 1),
        )
        return uniform(maximum_delay / 2, maximum_delay)

    def _retry_after_seconds(self, response: httpx.Response) -> float | None:
        value = response.headers.get("Retry-After")
        if value is None:
            return None
        try:
            seconds = float(value)
        except ValueError:
            return None
        if not isfinite(seconds) or seconds < 0:
            return None
        return min(seconds, self._max_backoff_seconds)

    def _write_cache(self, cache_path: Path, text: str) -> None:
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        temporary_path = cache_path.with_name(f".{cache_path.name}.{uuid4().hex}.tmp")
        try:
            temporary_path.write_text(text, encoding="utf-8")
            temporary_path.replace(cache_path)
        finally:
            temporary_path.unlink(missing_ok=True)
