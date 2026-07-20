"""Non-destructive URL health checks for canonical paper records."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol

import httpx
from pydantic import BaseModel, ConfigDict, HttpUrl

from event_camera_papers.models import Paper


@dataclass(frozen=True)
class LinkResponse:
    """Small response contract that makes link checks easy to test offline."""

    status_code: int
    url: str


class LinkClient(Protocol):
    """The only HTTP behaviour needed for non-mutating link checks."""

    def request(
        self,
        method: str,
        url: str,
        *,
        follow_redirects: bool,
        headers: Mapping[str, str] | None = None,
    ) -> object: ...


class LinkCheck(BaseModel):
    """One observed URL result; it never changes the associated paper."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: str
    url: HttpUrl
    status_code: int | None = None
    final_url: str | None = None
    checked_at: datetime
    method: str
    error: str | None = None

    @property
    def broken(self) -> bool:
        return self.error is not None or (self.status_code is not None and self.status_code >= 400)


def _urls(paper: Paper) -> tuple[tuple[str, HttpUrl], ...]:
    choices: tuple[tuple[str, HttpUrl | None], ...] = (
        ("paper", paper.paper_url),
        ("evidence", paper.evidence_url),
        ("code", paper.code_url),
        ("project", paper.project_url),
    )
    seen: set[str] = set()
    output: list[tuple[str, HttpUrl]] = []
    for kind, url in choices:
        if url is None or str(url) in seen:
            continue
        seen.add(str(url))
        output.append((kind, url))
    return tuple(output)


def _response_values(response: object) -> tuple[int, str]:
    if isinstance(response, LinkResponse):
        return response.status_code, response.url
    status_code = getattr(response, "status_code", None)
    url = getattr(response, "url", None)
    if not isinstance(status_code, int) or url is None:
        raise TypeError("link client returned a response without status_code and url")
    return status_code, str(url)


def _check_one(client: LinkClient, kind: str, url: HttpUrl, checked_at: datetime) -> LinkCheck:
    method = "HEAD"
    try:
        response = client.request("HEAD", str(url), follow_redirects=True)
        status_code, final_url = _response_values(response)
        if status_code in {403, 405}:
            method = "GET"
            response = client.request(
                "GET",
                str(url),
                follow_redirects=True,
                headers={"Range": "bytes=0-4095"},
            )
            status_code, final_url = _response_values(response)
        return LinkCheck(
            kind=kind,
            url=url,
            status_code=status_code,
            final_url=final_url,
            checked_at=checked_at,
            method=method,
        )
    except Exception as error:  # link health is diagnostic and must not block curation
        return LinkCheck(kind=kind, url=url, checked_at=checked_at, method=method, error=str(error))


def check_links(
    paper: Paper,
    *,
    client: LinkClient | None = None,
    checked_at: datetime | None = None,
) -> list[LinkCheck]:
    """Check canonical URLs with HEAD and bounded GET fallback, without mutation."""

    timestamp = datetime.now(timezone.utc) if checked_at is None else checked_at
    if client is not None:
        return [_check_one(client, kind, url, timestamp) for kind, url in _urls(paper)]

    with httpx.Client(timeout=20.0) as live_client:
        return [_check_one(live_client, kind, url, timestamp) for kind, url in _urls(paper)]


def broken_links(reports: Iterable[LinkCheck]) -> list[LinkCheck]:
    """Filter diagnostic reports only; callers retain their original papers."""

    return [report for report in reports if report.broken]
