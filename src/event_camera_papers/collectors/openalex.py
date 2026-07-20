"""Discovery collection from the OpenAlex works API."""

from collections.abc import Mapping, Sequence
from urllib.parse import urlencode

from pydantic import ValidationError

from event_camera_papers.collectors.base import CollectorParseError
from event_camera_papers.collectors.crossref import (
    DEFAULT_DISCOVERY_QUERIES,
    JsonTransport,
    _deduplicate,
    _mapping,
    _sorted,
    as_http_url,
    container_lookup,
)
from event_camera_papers.models import PaperCandidate, PublicationStatus, SourceKind
from event_camera_papers.normalization import normalize_doi, normalize_title


OPENALEX_WORKS_URL = "https://api.openalex.org/works"
OPENALEX_SELECT = "id,doi,title,publication_date,authorships,primary_location"


def _authors(raw_authorships: object) -> list[str]:
    if not isinstance(raw_authorships, list):
        return []
    authors: list[str] = []
    for raw_authorship in raw_authorships:
        if not isinstance(raw_authorship, Mapping):
            continue
        raw_author = raw_authorship.get("author")
        if not isinstance(raw_author, Mapping):
            continue
        name = raw_author.get("display_name")
        if isinstance(name, str) and name.strip():
            authors.append(name.strip())
    return authors


def _location(item: Mapping[str, object]) -> tuple[str | None, str | None]:
    raw_location = item.get("primary_location")
    if not isinstance(raw_location, Mapping):
        return None, None
    landing_page_url = raw_location.get("landing_page_url")
    raw_source = raw_location.get("source")
    source_name = raw_source.get("display_name") if isinstance(raw_source, Mapping) else None
    return (
        landing_page_url.strip()
        if isinstance(landing_page_url, str) and landing_page_url.strip()
        else None,
        source_name.strip() if isinstance(source_name, str) and source_name.strip() else None,
    )


def parse_openalex_works(
    payload: object, year: int, allowed_containers: Mapping[str, str] | Sequence[str]
) -> list[PaperCandidate]:
    """Decode OpenAlex index records without treating their venue claim as evidence."""

    root = _mapping(payload, source="OpenAlex", field="root")
    raw_results = root.get("results")
    if not isinstance(raw_results, list):
        raise CollectorParseError("OpenAlex payload field 'results' must be a list")
    containers = container_lookup(allowed_containers)
    candidates: list[PaperCandidate] = []
    for raw_result in raw_results:
        item = _mapping(raw_result, source="OpenAlex", field="results item")
        publication_date = item.get("publication_date")
        if not isinstance(publication_date, str) or not publication_date.startswith(f"{year}-"):
            continue
        paper_url, container = _location(item)
        venue = containers.get(normalize_title(container)) if container is not None else None
        if venue is None:
            continue
        title = item.get("title")
        if not isinstance(title, str) or not title.strip():
            raise CollectorParseError("OpenAlex record missing non-empty 'title'")
        doi_raw = item.get("doi")
        doi = normalize_doi(doi_raw) if isinstance(doi_raw, str) and doi_raw.strip() else None
        fallback_url = item.get("id")
        resolved_url = paper_url or (f"https://doi.org/{doi}" if doi is not None else fallback_url)
        if not isinstance(resolved_url, str) or not resolved_url.strip():
            raise CollectorParseError("OpenAlex allowed-container record is missing a landing URL")
        typed_url = as_http_url(resolved_url, source="OpenAlex", field="landing page")
        try:
            candidates.append(
                PaperCandidate(
                    title=title.strip(),
                    authors=_authors(item.get("authorships")),
                    year=year,
                    venue=venue,
                    paper_url=typed_url,
                    doi=doi,
                    source="openalex",
                    source_kind=SourceKind.INDEX,
                    claimed_status=PublicationStatus.UNVERIFIED,
                )
            )
        except ValidationError as error:
            raise CollectorParseError(f"OpenAlex record is invalid: {error}") from error
    return _sorted(candidates)


class OpenAlexCollector:
    """Collect configured venue claims from OpenAlex cursor pages as discovery data."""

    name = "openalex"

    def __init__(
        self,
        http: JsonTransport,
        *,
        allowed_containers: Mapping[str, str] | Sequence[str] = (),
        queries: Sequence[str] = DEFAULT_DISCOVERY_QUERIES,
        page_size: int = 100,
        api_url: str = OPENALEX_WORKS_URL,
    ) -> None:
        if page_size <= 0:
            raise ValueError("page_size must be positive")
        self._http = http
        self._allowed_containers = allowed_containers
        self._queries = tuple(query for query in queries if query.strip())
        self._page_size = page_size
        self._api_url = api_url

    @property
    def queries(self) -> tuple[str, ...]:
        return self._queries

    def collect(self, years: range) -> list[PaperCandidate]:
        candidates: list[PaperCandidate] = []
        for year in years:
            for query in self._queries:
                candidates.extend(self._collect_query(year, query))
        return _deduplicate(_sorted(candidates))

    def _collect_query(self, year: int, query: str) -> list[PaperCandidate]:
        cursor = "*"
        seen_cursors: set[str] = set()
        candidates: list[PaperCandidate] = []
        while cursor not in seen_cursors:
            seen_cursors.add(cursor)
            payload = self._http.get_json(self._query_url(year, query, cursor))
            candidates.extend(parse_openalex_works(payload, year, self._allowed_containers))
            root = _mapping(payload, source="OpenAlex", field="root")
            meta = _mapping(root.get("meta"), source="OpenAlex", field="meta")
            next_cursor = meta.get("next_cursor")
            if not isinstance(next_cursor, str) or not next_cursor.strip():
                break
            cursor = next_cursor
        return candidates

    def _query_url(self, year: int, query: str, cursor: str) -> str:
        parameters = {
            "search": query,
            "filter": f"from_publication_date:{year}-01-01,to_publication_date:{year}-12-31",
            "select": OPENALEX_SELECT,
            "per-page": str(self._page_size),
            "cursor": cursor,
        }
        return f"{self._api_url}?{urlencode(parameters)}"
