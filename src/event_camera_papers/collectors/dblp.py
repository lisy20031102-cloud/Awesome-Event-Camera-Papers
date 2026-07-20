"""Discovery collection from DBLP's public search endpoint."""

from collections.abc import Mapping, Sequence
from typing import cast
from urllib.parse import urlencode

from pydantic import ValidationError

from event_camera_papers.collectors.base import CollectorParseError
from event_camera_papers.collectors.crossref import (
    DEFAULT_DISCOVERY_QUERIES,
    JsonTransport,
    _deduplicate,
    _sorted,
    as_http_url,
    container_lookup,
)
from event_camera_papers.models import PaperCandidate, PublicationStatus, SourceKind
from event_camera_papers.normalization import normalize_doi, normalize_title


DBLP_SEARCH_URL = "https://dblp.org/search/publ/api"


def _mapping(value: object, *, field: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise CollectorParseError(f"DBLP payload field '{field}' must be a mapping")
    return cast(Mapping[str, object], value)


def _author_names(raw_authors: object) -> list[str]:
    if not isinstance(raw_authors, Mapping):
        return []
    raw_author = raw_authors.get("author")
    if isinstance(raw_author, str):
        return [raw_author.strip()] if raw_author.strip() else []
    if isinstance(raw_author, list):
        return [name.strip() for name in raw_author if isinstance(name, str) and name.strip()]
    return []


def _total_hits(hits: Mapping[str, object]) -> int | None:
    raw_total = hits.get("@total")
    if raw_total is None:
        return None
    try:
        total = int(raw_total) if isinstance(raw_total, (str, int)) else -1
    except ValueError as error:
        raise CollectorParseError(
            "DBLP payload field 'result.hits.@total' must be an integer"
        ) from error
    if total < 0:
        raise CollectorParseError("DBLP payload field 'result.hits.@total' must be non-negative")
    return total


def _raw_hits(payload: object) -> tuple[list[object], int | None]:
    root = _mapping(payload, field="root")
    result = _mapping(root.get("result"), field="result")
    hits = _mapping(result.get("hits"), field="result.hits")
    total = _total_hits(hits)
    raw_hits = hits.get("hit")
    if raw_hits is None and total == 0:
        return [], total
    if not isinstance(raw_hits, list):
        raise CollectorParseError("DBLP payload field 'result.hits.hit' must be a list")
    return raw_hits, total


def parse_dblp_search(
    payload: object, years: range, allowed_venues: Mapping[str, str] | Sequence[str]
) -> list[PaperCandidate]:
    """Decode DBLP hits as unverified index claims, even where a DOI is present."""

    raw_hits, _ = _raw_hits(payload)
    venues = container_lookup(allowed_venues)
    allowed_years = set(years)
    candidates: list[PaperCandidate] = []
    for raw_hit in raw_hits:
        hit = _mapping(raw_hit, field="result.hits.hit item")
        info = _mapping(hit.get("info"), field="result.hits.hit.info")
        raw_year = info.get("year")
        try:
            year = int(raw_year) if isinstance(raw_year, (str, int)) else -1
        except ValueError:
            continue
        if year not in allowed_years:
            continue
        raw_venue = info.get("venue")
        venue = venues.get(normalize_title(raw_venue)) if isinstance(raw_venue, str) else None
        if venue is None:
            continue
        title = info.get("title")
        if not isinstance(title, str) or not title.strip():
            raise CollectorParseError("DBLP record missing non-empty 'title'")
        raw_url = info.get("ee")
        if isinstance(raw_url, list):
            raw_url = next((url for url in raw_url if isinstance(url, str) and url.strip()), None)
        if not isinstance(raw_url, str) or not raw_url.strip():
            raise CollectorParseError(
                "DBLP allowed-venue record is missing an electronic edition URL"
            )
        typed_url = as_http_url(raw_url, source="DBLP", field="electronic edition")
        doi_raw = info.get("doi")
        doi = normalize_doi(doi_raw) if isinstance(doi_raw, str) and doi_raw.strip() else None
        try:
            candidates.append(
                PaperCandidate(
                    title=title.strip(),
                    authors=_author_names(info.get("authors")),
                    year=year,
                    venue=venue,
                    paper_url=typed_url,
                    doi=doi,
                    source="dblp",
                    source_kind=SourceKind.INDEX,
                    claimed_status=PublicationStatus.UNVERIFIED,
                )
            )
        except ValidationError as error:
            raise CollectorParseError(f"DBLP record is invalid: {error}") from error
    return _sorted(candidates)


class DBLPCollector:
    """Query DBLP for configured topic terms, retaining only configured venue claims."""

    name = "dblp"

    def __init__(
        self,
        http: JsonTransport,
        *,
        allowed_venues: Mapping[str, str] | Sequence[str] = (),
        queries: Sequence[str] = DEFAULT_DISCOVERY_QUERIES,
        page_size: int = 100,
        api_url: str = DBLP_SEARCH_URL,
    ) -> None:
        if page_size <= 0:
            raise ValueError("page_size must be positive")
        self._http = http
        self._allowed_venues = allowed_venues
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
        return _deduplicate(_sorted(candidates))

    def _collect_query(self, query: str, years: range) -> list[PaperCandidate]:
        offset = 0
        seen_offsets: set[int] = set()
        seen_fingerprints: set[tuple[str, ...]] = set()
        candidates: list[PaperCandidate] = []
        while offset not in seen_offsets:
            seen_offsets.add(offset)
            payload = self._http.get_json(self._query_url(query, offset))
            raw_hits, total = _raw_hits(payload)
            fingerprint = tuple(repr(hit) for hit in raw_hits)
            if fingerprint and fingerprint in seen_fingerprints:
                break
            seen_fingerprints.add(fingerprint)
            candidates.extend(parse_dblp_search(payload, years, self._allowed_venues))
            if not raw_hits:
                break
            next_offset = offset + len(raw_hits)
            if total is not None:
                if next_offset >= total:
                    break
            elif len(raw_hits) < self._page_size:
                break
            if next_offset <= offset or next_offset in seen_offsets:
                break
            offset = next_offset
        return candidates

    def _query_url(self, query: str, offset: int = 0) -> str:
        parameters = {"q": query, "format": "json", "f": str(offset), "h": str(self._page_size)}
        return f"{self._api_url}?{urlencode(parameters)}"
