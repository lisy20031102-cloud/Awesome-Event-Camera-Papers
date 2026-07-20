"""Unverified preprint discovery through arXiv's Atom API."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Protocol
from urllib.parse import urlencode
from xml.etree import ElementTree

from pydantic import ValidationError

from event_camera_papers.collectors.base import CollectorParseError
from event_camera_papers.collectors.crossref import (
    DEFAULT_DISCOVERY_QUERIES,
    _sorted,
    as_http_url,
)
from event_camera_papers.models import PaperCandidate, PublicationStatus, SourceKind
from event_camera_papers.normalization import normalize_arxiv_id


ARXIV_QUERY_URL = "https://export.arxiv.org/api/query"
ATOM_NAMESPACE = "{http://www.w3.org/2005/Atom}"
OPENSEARCH_NAMESPACE = "{http://a9.com/-/spec/opensearch/1.1/}"


class TextTransport(Protocol):
    """The minimal HTTP behaviour required by the arXiv Atom collector."""

    def get_text(self, url: str) -> str: ...


@dataclass(frozen=True)
class ArxivPage:
    """One parsed Atom page plus its optional OpenSearch pagination metadata."""

    candidates: list[PaperCandidate]
    entry_count: int
    fingerprint: tuple[str, ...]
    total_results: int | None
    start_index: int | None
    items_per_page: int | None


def _text(entry: ElementTree.Element, name: str, *, required: bool = False) -> str | None:
    value = entry.findtext(f"{ATOM_NAMESPACE}{name}")
    normalized = " ".join(value.split()) if isinstance(value, str) else ""
    if required and not normalized:
        raise CollectorParseError(f"arXiv entry missing non-empty '{name}'")
    return normalized or None


def _nonnegative_metadata(root: ElementTree.Element, name: str) -> int | None:
    value = root.findtext(f"{OPENSEARCH_NAMESPACE}{name}")
    if value is None or not value.strip():
        return None
    try:
        parsed = int(value)
    except ValueError as error:
        raise CollectorParseError(f"arXiv Atom metadata '{name}' must be an integer") from error
    if parsed < 0:
        raise CollectorParseError(f"arXiv Atom metadata '{name}' must be non-negative")
    return parsed


def parse_arxiv_page(feed: str, years: range) -> ArxivPage:
    """Parse one arXiv Atom page with optional OpenSearch metadata."""

    try:
        root = ElementTree.fromstring(feed)
    except ElementTree.ParseError as error:
        raise CollectorParseError(f"arXiv Atom feed is invalid: {error}") from error
    allowed_years = set(years)
    candidates: list[PaperCandidate] = []
    entries = root.findall(f"{ATOM_NAMESPACE}entry")
    for entry in entries:
        published = _text(entry, "published", required=True)
        assert published is not None
        try:
            year = date.fromisoformat(published.removesuffix("Z").split("T", maxsplit=1)[0]).year
        except ValueError as error:
            raise CollectorParseError(
                f"arXiv entry has invalid 'published' timestamp: {published}"
            ) from error
        if year not in allowed_years:
            continue
        identifier = _text(entry, "id", required=True)
        title = _text(entry, "title", required=True)
        assert identifier is not None and title is not None
        authors = [
            " ".join(name.split())
            for author in entry.findall(f"{ATOM_NAMESPACE}author")
            if (name := author.findtext(f"{ATOM_NAMESPACE}name")) and " ".join(name.split())
        ]
        try:
            candidates.append(
                PaperCandidate(
                    title=title,
                    authors=authors,
                    year=year,
                    abstract=_text(entry, "summary"),
                    paper_url=as_http_url(identifier, source="arXiv", field="id"),
                    arxiv_id=normalize_arxiv_id(identifier),
                    source="arxiv",
                    source_kind=SourceKind.PREPRINT,
                    claimed_status=PublicationStatus.UNVERIFIED,
                )
            )
        except ValidationError as error:
            raise CollectorParseError(f"arXiv entry is invalid: {error}") from error
    return ArxivPage(
        candidates=_sorted(candidates),
        entry_count=len(entries),
        fingerprint=tuple(ElementTree.tostring(entry, encoding="unicode") for entry in entries),
        total_results=_nonnegative_metadata(root, "totalResults"),
        start_index=_nonnegative_metadata(root, "startIndex"),
        items_per_page=_nonnegative_metadata(root, "itemsPerPage"),
    )


def parse_arxiv_feed(feed: str, years: range) -> list[PaperCandidate]:
    """Parse arXiv Atom entries; preprints never receive publication evidence here."""

    return parse_arxiv_page(feed, years).candidates


class ArxivCollector:
    """Search arXiv with configured discovery keywords and return only in-window preprints."""

    name = "arxiv"

    def __init__(
        self,
        http: TextTransport,
        *,
        queries: Sequence[str] = DEFAULT_DISCOVERY_QUERIES,
        page_size: int = 100,
        api_url: str = ARXIV_QUERY_URL,
    ) -> None:
        if page_size <= 0:
            raise ValueError("page_size must be positive")
        self._http = http
        self._queries = tuple(query for query in queries if query.strip())
        self._page_size = page_size
        self._api_url = api_url

    @property
    def queries(self) -> tuple[str, ...]:
        return self._queries

    def collect(self, years: range) -> list[PaperCandidate]:
        candidates: list[PaperCandidate] = []
        for query in self._queries:
            candidates.extend(self._collect_query(query, years))
        unique: dict[tuple[str, int], PaperCandidate] = {}
        for candidate in candidates:
            unique.setdefault((candidate.arxiv_id or candidate.title, candidate.year), candidate)
        return _sorted(list(unique.values()))

    def _collect_query(self, query: str, years: range) -> list[PaperCandidate]:
        start = 0
        seen_starts: set[int] = set()
        seen_fingerprints: set[tuple[str, ...]] = set()
        candidates: list[PaperCandidate] = []
        while start not in seen_starts:
            seen_starts.add(start)
            page = parse_arxiv_page(self._http.get_text(self._query_url(query, start)), years)
            if page.fingerprint and page.fingerprint in seen_fingerprints:
                break
            seen_fingerprints.add(page.fingerprint)
            candidates.extend(page.candidates)
            if page.entry_count == 0:
                break

            step = (
                page.items_per_page
                if page.items_per_page and page.items_per_page > 0
                else self._page_size
            )
            page_start = page.start_index if page.start_index is not None else start
            next_start = page_start + step
            if page.total_results is not None:
                if next_start >= page.total_results:
                    break
            elif page.entry_count < self._page_size:
                break
            if next_start <= start or next_start in seen_starts:
                break
            start = next_start
        return candidates

    def _query_url(self, query: str, start: int = 0) -> str:
        parameters = {
            "search_query": f'all:"{query}"',
            "start": str(start),
            "max_results": str(self._page_size),
            "sortBy": "submittedDate",
            "sortOrder": "descending",
        }
        return f"{self._api_url}?{urlencode(parameters)}"
