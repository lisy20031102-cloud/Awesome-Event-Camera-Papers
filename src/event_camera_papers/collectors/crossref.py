"""Publisher-backed Crossref work collection."""

from collections.abc import Mapping, Sequence
from typing import Protocol, cast
from urllib.parse import urlencode

from pydantic import HttpUrl, ValidationError

from event_camera_papers.collectors.base import CollectorParseError
from event_camera_papers.models import PaperCandidate, PublicationStatus, SourceKind
from event_camera_papers.normalization import normalize_doi, normalize_title


CROSSREF_WORKS_URL = "https://api.crossref.org/works"
CROSSREF_SELECT = "DOI,title,author,container-title,published-print,published-online,issued,URL"
DEFAULT_DISCOVERY_QUERIES = ("event camera", "spiking neural network")


class JsonTransport(Protocol):
    """The JSON behaviour required by Crossref and other index collectors."""

    def get_json(self, url: str) -> object: ...


def _mapping(value: object, *, source: str, field: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise CollectorParseError(f"{source} payload field '{field}' must be a mapping")
    return cast(Mapping[str, object], value)


def _list(value: object, *, source: str, field: str) -> list[object]:
    if not isinstance(value, list):
        raise CollectorParseError(f"{source} payload field '{field}' must be a list")
    return value


def as_http_url(value: str, *, source: str, field: str) -> HttpUrl:
    """Validate a source-provided URL before constructing a typed candidate."""

    try:
        return HttpUrl(value)
    except ValueError as error:
        raise CollectorParseError(f"{source} record has invalid '{field}' URL") from error


def container_lookup(containers: Mapping[str, str] | Sequence[str]) -> dict[str, str]:
    """Return case-insensitive container names mapped to canonical venue names."""

    if isinstance(containers, Mapping):
        return {
            normalize_title(container): canonical
            for container, canonical in containers.items()
            if container.strip() and canonical.strip()
        }
    return {normalize_title(container): container for container in containers if container.strip()}


def _authors(raw_authors: object) -> list[str]:
    if raw_authors is None:
        return []
    authors = _list(raw_authors, source="Crossref", field="author")
    parsed: list[str] = []
    for raw_author in authors:
        author = _mapping(raw_author, source="Crossref", field="author item")
        name = author.get("name")
        if isinstance(name, str) and name.strip():
            parsed.append(name.strip())
            continue
        parts = [
            part.strip()
            for part in (author.get("given"), author.get("family"))
            if isinstance(part, str)
        ]
        if parts:
            parsed.append(" ".join(parts))
    return parsed


def _record_year(record: Mapping[str, object]) -> int | None:
    for field in ("published-print", "published-online", "issued"):
        value = record.get(field)
        if not isinstance(value, Mapping):
            continue
        date_parts = value.get("date-parts")
        if not isinstance(date_parts, list) or not date_parts:
            continue
        first = date_parts[0]
        if isinstance(first, list) and first and isinstance(first[0], int):
            return first[0]
    return None


def _sorted(candidates: list[PaperCandidate]) -> list[PaperCandidate]:
    return sorted(
        candidates, key=lambda paper: (paper.year, normalize_title(paper.title), paper.doi or "")
    )


def parse_crossref_works(
    payload: object, year: int, allowed_containers: Mapping[str, str] | Sequence[str]
) -> list[PaperCandidate]:
    """Decode one Crossref response, granting publisher evidence only when justified."""

    root = _mapping(payload, source="Crossref", field="root")
    message = _mapping(root.get("message"), source="Crossref", field="message")
    items = _list(message.get("items"), source="Crossref", field="message.items")
    containers = container_lookup(allowed_containers)
    candidates: list[PaperCandidate] = []
    for raw_item in items:
        item = _mapping(raw_item, source="Crossref", field="message.items item")
        raw_containers = item.get("container-title")
        if (
            not isinstance(raw_containers, list)
            or not raw_containers
            or not isinstance(raw_containers[0], str)
        ):
            continue
        venue = containers.get(normalize_title(raw_containers[0]))
        if venue is None or _record_year(item) != year:
            continue

        titles = _list(item.get("title"), source="Crossref", field="title")
        if not titles or not isinstance(titles[0], str) or not titles[0].strip():
            raise CollectorParseError("Crossref record missing non-empty 'title'")
        doi_raw = item.get("DOI")
        doi = normalize_doi(doi_raw) if isinstance(doi_raw, str) and doi_raw.strip() else None
        source_url = item.get("URL")
        raw_paper_url = f"https://doi.org/{doi}" if doi is not None else source_url
        if not isinstance(raw_paper_url, str) or not raw_paper_url.strip():
            raise CollectorParseError("Crossref allowed-container record has neither DOI nor URL")
        paper_url = as_http_url(raw_paper_url, source="Crossref", field="URL")
        evidence_url = (
            as_http_url(f"https://doi.org/{doi}", source="Crossref", field="DOI")
            if doi is not None
            else None
        )
        try:
            candidates.append(
                PaperCandidate(
                    title=titles[0].strip(),
                    authors=_authors(item.get("author")),
                    year=year,
                    venue=venue,
                    paper_url=paper_url,
                    evidence_url=evidence_url,
                    doi=doi,
                    source="crossref",
                    source_kind=SourceKind.PUBLISHER,
                    claimed_status=(
                        PublicationStatus.PUBLISHED
                        if doi is not None
                        else PublicationStatus.UNVERIFIED
                    ),
                )
            )
        except ValidationError as error:
            raise CollectorParseError(f"Crossref record is invalid: {error}") from error
    return _sorted(candidates)


class CrossrefCollector:
    """Collect allowed publisher containers using cursor pagination."""

    name = "crossref"

    def __init__(
        self,
        http: JsonTransport,
        *,
        allowed_containers: Mapping[str, str] | Sequence[str] = (),
        queries: Sequence[str] = DEFAULT_DISCOVERY_QUERIES,
        page_size: int = 100,
        api_url: str = CROSSREF_WORKS_URL,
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
        """Collect every page up to its cursor boundary without trusting unallowed venues."""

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
            candidates.extend(parse_crossref_works(payload, year, self._allowed_containers))
            root = _mapping(payload, source="Crossref", field="root")
            message = _mapping(root.get("message"), source="Crossref", field="message")
            items = _list(message.get("items"), source="Crossref", field="message.items")
            if not items:
                break
            next_cursor = message.get("next-cursor")
            if not isinstance(next_cursor, str) or not next_cursor.strip():
                break
            cursor = next_cursor
        return candidates

    def _query_url(self, year: int, query: str, cursor: str) -> str:
        parameters = {
            "query": query,
            "filter": f"from-pub-date:{year}-01-01,until-pub-date:{year}-12-31",
            "select": CROSSREF_SELECT,
            "rows": str(self._page_size),
            "cursor": cursor,
        }
        return f"{self._api_url}?{urlencode(parameters)}"


def _deduplicate(candidates: list[PaperCandidate]) -> list[PaperCandidate]:
    unique: dict[tuple[int, str, str], PaperCandidate] = {}
    for candidate in candidates:
        identity = (candidate.year, candidate.doi or "", normalize_title(candidate.title))
        unique.setdefault(identity, candidate)
    return _sorted(list(unique.values()))
