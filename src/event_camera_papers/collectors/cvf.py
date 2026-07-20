"""Collector for official CVF Open Access proceedings."""

from collections.abc import Mapping
from typing import Protocol
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup
from bs4.element import Tag
from pydantic import HttpUrl

from event_camera_papers.collectors.base import CollectorParseError
from event_camera_papers.models import PaperCandidate, PublicationStatus, SourceKind


CVF_TITLE_SELECTOR = "dt.ptitle"
CVF_PAPER_LINK_SELECTOR = "a[href]"
CVF_AUTHOR_CONTAINER_TAG = "dd"
CVF_SUPPORTED_VENUES = ("CVPR", "ICCV", "WACV")
CVF_OFFICIAL_HOSTS = frozenset({"openaccess.thecvf.com"})
DEFAULT_CVF_PROCEEDINGS_URLS = {
    ("CVPR", 2024): "https://openaccess.thecvf.com/CVPR2024?day=all",
    ("CVPR", 2025): "https://openaccess.thecvf.com/CVPR2025?day=all",
    ("CVPR", 2026): "https://openaccess.thecvf.com/CVPR2026?day=all",
    ("ICCV", 2025): "https://openaccess.thecvf.com/ICCV2025?day=all",
    ("WACV", 2024): "https://openaccess.thecvf.com/WACV2024?day=all",
    ("WACV", 2025): "https://openaccess.thecvf.com/WACV2025?day=all",
    ("WACV", 2026): "https://openaccess.thecvf.com/WACV2026?day=all",
}


class TextTransport(Protocol):
    """The minimal HTTP behavior required by an HTML proceedings adapter."""

    def get_text(self, url: str) -> str: ...


def _authors_from_text(text: str, *, source: str) -> list[str]:
    separator = ";" if ";" in text else ","
    authors = [author.strip() for author in text.split(separator) if author.strip()]
    if not authors:
        raise CollectorParseError(f"{source} proceedings paper missing authors")
    return authors


def _title_link(entry: Tag, *, source: str) -> Tag:
    link = entry.select_one(CVF_PAPER_LINK_SELECTOR)
    if not isinstance(link, Tag) or not link.get("href"):
        raise CollectorParseError(f"{source} proceedings paper missing official paper link")
    if not link.get_text(strip=True):
        raise CollectorParseError(f"{source} proceedings paper missing title text")
    return link


def official_paper_url(
    href: str, *, source: str, proceedings_url: str, official_hosts: frozenset[str]
) -> HttpUrl:
    """Resolve a relative official link and reject untrusted or malformed destinations."""

    if not href.strip():
        raise CollectorParseError(f"{source} proceedings paper has an empty official paper link")
    try:
        resolved_url = urljoin(proceedings_url, href.strip())
        parts = urlsplit(resolved_url)
        hostname = parts.hostname
    except ValueError as error:
        raise CollectorParseError(
            f"{source} proceedings paper link is invalid: {href!r}"
        ) from error
    if parts.scheme not in {"http", "https"}:
        raise CollectorParseError(f"{source} proceedings paper link must use http or https")
    if hostname is None or parts.username is not None or parts.password is not None:
        raise CollectorParseError(f"{source} proceedings paper link is invalid: {href!r}")
    if hostname.casefold().rstrip(".") not in official_hosts:
        raise CollectorParseError(
            f"{source} proceedings paper link must resolve to an official host"
        )
    try:
        return HttpUrl(resolved_url)
    except ValueError as error:
        raise CollectorParseError(
            f"{source} proceedings paper link is invalid: {href!r}"
        ) from error


def parse_cvf_proceedings(
    html: str, year: int, venue: str, proceedings_url: str
) -> list[PaperCandidate]:
    """Parse a CVF proceedings listing without applying topic relevance rules."""

    soup = BeautifulSoup(html, "html.parser")
    entries = soup.select(CVF_TITLE_SELECTOR)
    if not entries:
        raise CollectorParseError(
            f"CVF proceedings missing paper title selector '{CVF_TITLE_SELECTOR}'"
        )

    candidates: list[PaperCandidate] = []
    for entry in entries:
        link = _title_link(entry, source="CVF")
        author_container = entry.find_next_sibling(CVF_AUTHOR_CONTAINER_TAG)
        if not isinstance(author_container, Tag):
            raise CollectorParseError("CVF proceedings paper missing author container 'dd'")
        paper_url = official_paper_url(
            str(link["href"]),
            source="CVF",
            proceedings_url=proceedings_url,
            official_hosts=CVF_OFFICIAL_HOSTS,
        )
        candidates.append(
            PaperCandidate(
                title=link.get_text(" ", strip=True),
                authors=_authors_from_text(
                    author_container.get_text(" ", strip=True), source="CVF"
                ),
                year=year,
                venue=venue,
                paper_url=paper_url,
                evidence_url=paper_url,
                source="cvf",
                source_kind=SourceKind.OFFICIAL,
                claimed_status=PublicationStatus.PUBLISHED,
            )
        )
    return candidates


class CVFCollector:
    """Collect published papers from configured CVF proceedings pages."""

    name = "cvf"

    def __init__(
        self,
        http: TextTransport,
        *,
        proceedings_urls: Mapping[tuple[str, int], str] | None = None,
        venues: tuple[str, ...] = CVF_SUPPORTED_VENUES,
    ) -> None:
        self._http = http
        self._proceedings_urls = proceedings_urls
        self._venues = venues

    def collect(self, years: range) -> list[PaperCandidate]:
        candidates: list[PaperCandidate] = []
        proceedings_urls = (
            DEFAULT_CVF_PROCEEDINGS_URLS
            if self._proceedings_urls is None
            else self._proceedings_urls
        )
        for venue in self._venues:
            for year in years:
                proceedings_url = proceedings_urls.get((venue, year))
                if proceedings_url is None:
                    continue
                candidates.extend(
                    parse_cvf_proceedings(
                        self._http.get_text(proceedings_url), year, venue, proceedings_url
                    )
                )
        return candidates
