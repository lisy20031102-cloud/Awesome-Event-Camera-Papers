import httpx
import pytest
import respx

from event_camera_papers.http import CachedHttpClient


@respx.mock
def test_get_json_retries_transient_failures_and_caches_success(tmp_path) -> None:
    url = "https://api.example.test/papers"
    route = respx.get(url).mock(
        side_effect=[
            httpx.Response(503, text="temporarily unavailable"),
            httpx.Response(503, text="temporarily unavailable"),
            httpx.Response(200, json={"papers": ["EventGPT"]}),
        ]
    )
    delays: list[float] = []
    client = CachedHttpClient(
        client=httpx.Client(trust_env=False),
        cache_dir=tmp_path,
        timeout_seconds=1,
        retries=3,
        max_backoff_seconds=2,
        sleep=delays.append,
    )

    assert client.get_json(url) == {"papers": ["EventGPT"]}
    assert route.call_count == 3
    assert len(delays) == 2
    assert all(0 < delay <= 2 for delay in delays)

    assert client.get_json(url) == {"papers": ["EventGPT"]}
    assert route.call_count == 3


@respx.mock
def test_get_text_honors_capped_numeric_retry_after(tmp_path) -> None:
    url = "https://api.example.test/rate-limited"
    route = respx.get(url).mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "60"}),
            httpx.Response(200, text="available"),
        ]
    )
    delays: list[float] = []
    client = CachedHttpClient(
        client=httpx.Client(trust_env=False),
        cache_dir=tmp_path,
        timeout_seconds=1,
        retries=2,
        max_backoff_seconds=2,
        sleep=delays.append,
    )

    assert client.get_text(url) == "available"
    assert route.call_count == 2
    assert delays == [2]


@respx.mock
def test_get_text_retries_bounded_transient_transport_failures(tmp_path) -> None:
    url = "https://api.example.test/transient-network"
    route = respx.get(url).mock(
        side_effect=[
            httpx.ConnectError("reset"),
            httpx.ReadTimeout("timeout"),
            httpx.Response(200, text="recovered"),
        ]
    )
    delays: list[float] = []
    client = CachedHttpClient(
        client=httpx.Client(trust_env=False),
        cache_dir=tmp_path,
        retries=3,
        max_backoff_seconds=1,
        sleep=delays.append,
    )

    assert client.get_text(url) == "recovered"
    assert route.call_count == 3
    assert len(delays) == 2
    assert all(0 < value <= 1 for value in delays)


@respx.mock
def test_get_text_does_not_retry_invalid_url_configuration(tmp_path) -> None:
    client = CachedHttpClient(httpx.Client(trust_env=False), tmp_path, retries=3)

    with pytest.raises(httpx.UnsupportedProtocol):
        client.get_text("ftp://not-http.example.test/paper")


@respx.mock
def test_get_text_does_not_cache_error_bodies_or_authenticated_requests(tmp_path) -> None:
    url = "https://api.example.test/private-papers"
    route = respx.get(url).mock(
        side_effect=[
            httpx.Response(500, text="error body must not be cached"),
            httpx.Response(200, text="authenticated response"),
            httpx.Response(200, text="authenticated response"),
        ]
    )
    client = CachedHttpClient(
        client=httpx.Client(trust_env=False),
        cache_dir=tmp_path,
        timeout_seconds=1,
        retries=1,
    )

    with pytest.raises(httpx.HTTPStatusError):
        client.get_text(url)
    assert list(tmp_path.iterdir()) == []

    assert (
        client.get_text(url, headers={"Authorization": "Bearer secret"}) == "authenticated response"
    )
    assert (
        client.get_text(url, headers={"Authorization": "Bearer secret"}) == "authenticated response"
    )
    assert route.call_count == 3
    assert list(tmp_path.iterdir()) == []


@respx.mock
def test_get_text_does_not_cache_or_reuse_client_auth_responses(tmp_path) -> None:
    url = "https://api.example.test/authenticated"
    route = respx.get(url).mock(
        side_effect=[
            httpx.Response(200, text="private response"),
            httpx.Response(200, text="public response"),
        ]
    )
    authenticated = CachedHttpClient(
        client=httpx.Client(auth=("user", "password"), trust_env=False),
        cache_dir=tmp_path,
        timeout_seconds=1,
        retries=1,
    )
    public = CachedHttpClient(
        client=httpx.Client(trust_env=False),
        cache_dir=tmp_path,
        timeout_seconds=1,
        retries=1,
    )

    assert authenticated.get_text(url) == "private response"
    assert list(tmp_path.iterdir()) == []
    assert public.get_text(url) == "public response"
    assert route.call_count == 2


@respx.mock
def test_get_text_does_not_cache_or_reuse_non_allowlisted_header_responses(tmp_path) -> None:
    url = "https://api.example.test/token-authenticated"
    route = respx.get(url).mock(
        side_effect=[
            httpx.Response(200, text="private token response"),
            httpx.Response(200, text="public response"),
        ]
    )
    token_client = CachedHttpClient(
        client=httpx.Client(headers={"X-Auth-Token": "secret"}, trust_env=False),
        cache_dir=tmp_path,
        timeout_seconds=1,
        retries=1,
    )
    public_client = CachedHttpClient(
        client=httpx.Client(trust_env=False),
        cache_dir=tmp_path,
        timeout_seconds=1,
        retries=1,
    )

    assert token_client.get_text(url) == "private token response"
    assert list(tmp_path.iterdir()) == []
    assert public_client.get_text(url) == "public response"
    assert route.call_count == 2


@respx.mock
def test_get_text_does_not_cache_when_request_hooks_are_configured(tmp_path) -> None:
    url = "https://api.example.test/hooked"
    route = respx.get(url).mock(
        side_effect=[
            httpx.Response(200, text="first private response"),
            httpx.Response(200, text="second private response"),
        ]
    )

    def add_authorization(request: httpx.Request) -> None:
        request.headers["Authorization"] = "Bearer secret"

    client = CachedHttpClient(
        client=httpx.Client(event_hooks={"request": [add_authorization]}, trust_env=False),
        cache_dir=tmp_path,
        timeout_seconds=1,
        retries=1,
    )

    assert client.get_text(url) == "first private response"
    assert client.get_text(url) == "second private response"
    assert route.call_count == 2
    assert list(tmp_path.iterdir()) == []
