"""Official OpenReview collector with explicit v2 and v1 response decoding."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol, cast
from urllib.parse import urlencode

from pydantic import HttpUrl

from event_camera_papers.collectors.base import CollectorParseError
from event_camera_papers.models import PaperCandidate, PublicationStatus, SourceKind


OPENREVIEW_API_V2_URL = "https://api2.openreview.net/notes"
OPENREVIEW_FORUM_URL = "https://openreview.net/forum?id={note_id}"
OPENREVIEW_RESPONSE_NOTES_KEY = "notes"
OPENREVIEW_CONTENT_KEY = "content"
OPENREVIEW_VALUE_KEY = "value"
OPENREVIEW_DEFAULT_PAGE_SIZE = 1000

DEFAULT_VENUE_IDS: dict[str, dict[int, str]] = {
    "ICLR": {
        2024: "ICLR.cc/2024/Conference",
        2025: "ICLR.cc/2025/Conference",
        2026: "ICLR.cc/2026/Conference",
    },
    "NeurIPS": {
        2024: "NeurIPS.cc/2024/Conference",
        2025: "NeurIPS.cc/2025/Conference",
        2026: "NeurIPS.cc/2026/Conference",
    },
    "CoRL": {
        2024: "robot-learning.org/CoRL/2024/Conference",
        2025: "robot-learning.org/CoRL/2025/Conference",
        2026: "robot-learning.org/CoRL/2026/Conference",
    },
}


class JsonTransport(Protocol):
    """The minimal HTTP behavior required by the OpenReview adapter."""

    def get_json(self, url: str) -> Any: ...


@dataclass(frozen=True)
class OpenReviewNote:
    """The API-version-neutral fields needed to construct a candidate."""

    note_id: str
    title: str
    authors: tuple[str, ...]
    decision: str | None
    venue_id: str | None


def _notes_from_payload(payload: object, *, api_version: str) -> list[Mapping[str, object]]:
    if not isinstance(payload, Mapping):
        raise CollectorParseError(f"OpenReview {api_version} response must be a mapping")
    raw_notes = payload.get(OPENREVIEW_RESPONSE_NOTES_KEY)
    if not isinstance(raw_notes, list):
        raise CollectorParseError(
            f"OpenReview {api_version} response missing list field '{OPENREVIEW_RESPONSE_NOTES_KEY}'"
        )
    if not all(isinstance(note, Mapping) for note in raw_notes):
        raise CollectorParseError(f"OpenReview {api_version} response contains a non-mapping note")
    return list(raw_notes)


def _required_string(value: object, *, field: str, api_version: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise CollectorParseError(f"OpenReview {api_version} note missing non-empty '{field}'")
    return value.strip()


def _optional_string(value: object, *, field: str, api_version: str) -> str | None:
    if value is None:
        return None
    return _required_string(value, field=field, api_version=api_version)


def _authors(value: object, *, api_version: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(
        isinstance(author, str) and author.strip() for author in value
    ):
        raise CollectorParseError(f"OpenReview {api_version} note missing string-list 'authors'")
    return tuple(author.strip() for author in value)


def _content_field(
    content: Mapping[str, object],
    field: str,
    *,
    api_version: str,
    required: bool = False,
) -> object | None:
    value = content.get(field)
    if value is None and field == "venueid":
        value = content.get("venue_id")
    if value is None and required:
        raise CollectorParseError(f"OpenReview {api_version} note missing '{field}'")
    return value


def decode_openreview_v2(payload: object) -> list[OpenReviewNote]:
    """Decode OpenReview API v2's ``{value: ...}`` content representation."""

    notes: list[OpenReviewNote] = []
    for raw_note in _notes_from_payload(payload, api_version="v2"):
        raw_content = raw_note.get(OPENREVIEW_CONTENT_KEY)
        if not isinstance(raw_content, Mapping):
            raise CollectorParseError("OpenReview v2 note missing mapping 'content'")

        def value_for(field: str, *, required: bool = False) -> object | None:
            wrapped = _content_field(raw_content, field, api_version="v2", required=required)
            if wrapped is None:
                return None
            if not isinstance(wrapped, Mapping) or OPENREVIEW_VALUE_KEY not in wrapped:
                raise CollectorParseError(f"OpenReview v2 note field '{field}' missing 'value'")
            return cast(Mapping[str, object], wrapped)[OPENREVIEW_VALUE_KEY]

        notes.append(
            OpenReviewNote(
                note_id=_required_string(raw_note.get("id"), field="id", api_version="v2"),
                title=_required_string(
                    value_for("title", required=True), field="title", api_version="v2"
                ),
                authors=_authors(value_for("authors", required=True), api_version="v2"),
                decision=_optional_string(
                    value_for("decision"), field="decision", api_version="v2"
                ),
                venue_id=_optional_string(value_for("venueid"), field="venueid", api_version="v2"),
            )
        )
    return notes


def decode_openreview_v1(payload: object) -> list[OpenReviewNote]:
    """Decode OpenReview API v1's direct-value content representation."""

    notes: list[OpenReviewNote] = []
    for raw_note in _notes_from_payload(payload, api_version="v1"):
        raw_content = raw_note.get(OPENREVIEW_CONTENT_KEY)
        if not isinstance(raw_content, Mapping):
            raise CollectorParseError("OpenReview v1 note missing mapping 'content'")
        notes.append(
            OpenReviewNote(
                note_id=_required_string(raw_note.get("id"), field="id", api_version="v1"),
                title=_required_string(
                    _content_field(raw_content, "title", api_version="v1", required=True),
                    field="title",
                    api_version="v1",
                ),
                authors=_authors(
                    _content_field(raw_content, "authors", api_version="v1", required=True),
                    api_version="v1",
                ),
                decision=_optional_string(
                    _content_field(raw_content, "decision", api_version="v1"),
                    field="decision",
                    api_version="v1",
                ),
                venue_id=_optional_string(
                    _content_field(raw_content, "venueid", api_version="v1"),
                    field="venueid",
                    api_version="v1",
                ),
            )
        )
    return notes


class OpenReviewCollector:
    """Collect accepted papers from configured official OpenReview venue IDs."""

    name = "openreview"

    def __init__(
        self,
        http: JsonTransport,
        *,
        venue_ids: Mapping[str, Mapping[int, str]] | None = None,
        api_url: str = OPENREVIEW_API_V2_URL,
        page_size: int = OPENREVIEW_DEFAULT_PAGE_SIZE,
    ) -> None:
        if page_size <= 0:
            raise ValueError("page_size must be positive")
        self._http = http
        self._venue_ids = venue_ids if venue_ids is not None else DEFAULT_VENUE_IDS
        self._api_url = api_url
        self._page_size = page_size

    def collect(self, years: range) -> list[PaperCandidate]:
        """Query each configured venue/year and retain only official acceptances."""

        candidates: list[PaperCandidate] = []
        for venue, yearly_ids in self._venue_ids.items():
            for year in years:
                venue_id = yearly_ids.get(year)
                if venue_id is None:
                    continue
                notes = self._fetch_all_notes(venue_id)
                candidates.extend(self._accepted_candidates(notes, year, venue, venue_id))
        return candidates

    def _query_url(self, venue_id: str, offset: int) -> str:
        query = urlencode(
            {"content.venueid": venue_id, "limit": str(self._page_size), "offset": str(offset)}
        )
        return f"{self._api_url}?{query}"

    def _fetch_all_notes(self, venue_id: str) -> list[OpenReviewNote]:
        """Use offset pagination for either decoded API representation until exhaustion."""

        offset = 0
        seen_note_ids: set[str] = set()
        notes: list[OpenReviewNote] = []
        while True:
            page = self._decode(self._http.get_json(self._query_url(venue_id, offset)))
            if not page:
                return notes

            new_notes = [note for note in page if note.note_id not in seen_note_ids]
            if not new_notes:
                raise CollectorParseError(
                    f"OpenReview pagination made no progress at offset {offset}; refusing to truncate"
                )
            seen_note_ids.update(note.note_id for note in new_notes)
            notes.extend(new_notes)
            if len(page) < self._page_size:
                return notes
            offset += len(page)

    @staticmethod
    def _decode(payload: object) -> list[OpenReviewNote]:
        try:
            return decode_openreview_v2(payload)
        except CollectorParseError as v2_error:
            try:
                return decode_openreview_v1(payload)
            except CollectorParseError as v1_error:
                raise CollectorParseError(
                    f"OpenReview payload failed v2 decoding ({v2_error}); "
                    f"v1 fallback failed ({v1_error})"
                ) from v1_error

    @staticmethod
    def _accepted_candidates(
        notes: list[OpenReviewNote], year: int, venue: str, accepted_venue_id: str
    ) -> list[PaperCandidate]:
        candidates: list[PaperCandidate] = []
        for note in notes:
            has_accept_decision = note.decision is not None and "accept" in note.decision.casefold()
            has_accepted_venue = note.venue_id == accepted_venue_id
            if not has_accept_decision and not has_accepted_venue:
                continue
            forum_url = OPENREVIEW_FORUM_URL.format(note_id=note.note_id)
            candidates.append(
                PaperCandidate(
                    title=note.title,
                    authors=list(note.authors),
                    year=year,
                    venue=venue,
                    paper_url=HttpUrl(forum_url),
                    evidence_url=HttpUrl(forum_url),
                    source="openreview",
                    source_kind=SourceKind.OFFICIAL,
                    claimed_status=PublicationStatus.ACCEPTED,
                )
            )
        return candidates
