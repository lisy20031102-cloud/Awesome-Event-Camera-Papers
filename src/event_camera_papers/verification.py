"""Source-priority publication verification with an explicit review queue."""

from collections.abc import Iterable
from datetime import date
from enum import StrEnum
from typing import cast

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, model_validator

from event_camera_papers.config import Venue, VenueConfig
from event_camera_papers.deduplication import MergedCandidate
from event_camera_papers.models import (
    Catalog,
    Paper,
    PaperCandidate,
    PublicationStatus,
    SourceKind,
)
from event_camera_papers.normalization import normalize_doi, normalize_title, paper_id


class ReviewReason(StrEnum):
    """Stable, machine-readable reasons that prevent public publication."""

    NO_QUALIFYING_EVIDENCE = "no_qualifying_evidence"
    AUTHORITATIVE_STATUS_UNVERIFIED = "authoritative_status_unverified"
    MISSING_VENUE = "missing_venue"
    UNKNOWN_VENUE = "unknown_venue"
    MISSING_CATALOG = "missing_catalog"
    CONTRADICTORY_AUTHORITATIVE_METADATA = "contradictory_authoritative_metadata"
    PUBLISHER_EVIDENCE_NOT_QUALIFYING = "publisher_evidence_not_qualifying"
    STABLE_ID_COLLISION = "stable_id_collision"


class CandidateProvenance(BaseModel):
    """Concise provenance retained alongside an unresolved candidate group."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    source: str
    source_kind: SourceKind
    claimed_status: PublicationStatus
    evidence_url: HttpUrl | None = None
    venue: str | None = None
    year: int


class ReviewItem(BaseModel):
    """A deterministic, evidence-preserving record for human review."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    title: str
    records: tuple[PaperCandidate, ...] = Field(min_length=1)
    reasons: tuple[ReviewReason, ...] = Field(min_length=1)
    provenance: tuple[CandidateProvenance, ...] = Field(min_length=1)


class VerificationResult(BaseModel):
    """Exactly one publication decision for a merged work."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    paper: Paper | None = None
    review: ReviewItem | None = None

    @model_validator(mode="after")
    def has_one_outcome(self) -> "VerificationResult":
        if (self.paper is None) == (self.review is None):
            raise ValueError("verification result must contain exactly one of paper or review")
        return self


_SOURCE_PRIORITY: dict[SourceKind, int] = {
    SourceKind.OFFICIAL: 0,
    SourceKind.PUBLISHER: 1,
    SourceKind.INDEX: 2,
    SourceKind.PREPRINT: 3,
}
_STATUS_PRIORITY: dict[PublicationStatus, int] = {
    PublicationStatus.PUBLISHED: 0,
    PublicationStatus.ACCEPTED: 1,
    PublicationStatus.UNVERIFIED: 2,
}


def _candidate_key(candidate: PaperCandidate) -> tuple[int, int, str, str, str]:
    return (
        _SOURCE_PRIORITY[candidate.source_kind],
        _STATUS_PRIORITY[candidate.claimed_status],
        candidate.source.casefold(),
        str(candidate.evidence_url or ""),
        str(candidate.paper_url),
    )


def _ordered(records: Iterable[PaperCandidate]) -> tuple[PaperCandidate, ...]:
    return tuple(sorted(records, key=_candidate_key))


def _venue_lookup(venues: VenueConfig) -> dict[str, Venue]:
    lookup: dict[str, Venue] = {}
    for venue in venues.venues:
        for value in (venue.name, *venue.aliases):
            lookup[normalize_title(value)] = venue
    return lookup


def _canonical_venue(candidate: PaperCandidate, lookup: dict[str, Venue]) -> Venue | None:
    if candidate.venue is None:
        return None
    return lookup.get(normalize_title(candidate.venue))


def _qualifying_publisher(candidate: PaperCandidate, lookup: dict[str, Venue]) -> bool:
    """Return whether publisher metadata is enough to establish a journal publication.

    Crossref candidates are emitted as ``publisher`` only after their container
    has been allow-listed.  A normalized DOI and configured journal still make
    the qualifying rule explicit and protect against malformed enrichment.
    """

    venue = _canonical_venue(candidate, lookup)
    return (
        candidate.source_kind is SourceKind.PUBLISHER
        and candidate.claimed_status is PublicationStatus.PUBLISHED
        and venue is not None
        and venue.family == "journal"
        and bool(candidate.doi and normalize_doi(candidate.doi))
        and candidate.evidence_url is not None
    )


def _provenance(records: Iterable[PaperCandidate]) -> tuple[CandidateProvenance, ...]:
    return tuple(
        CandidateProvenance(
            source=record.source,
            source_kind=record.source_kind,
            claimed_status=record.claimed_status,
            evidence_url=record.evidence_url,
            venue=record.venue,
            year=record.year,
        )
        for record in _ordered(records)
    )


def _review(
    records: tuple[PaperCandidate, ...], reasons: Iterable[ReviewReason]
) -> VerificationResult:
    unique_reasons = tuple(sorted(set(reasons), key=lambda reason: reason.value))
    return VerificationResult(
        review=ReviewItem(
            title=records[0].title,
            records=records,
            reasons=unique_reasons,
            provenance=_provenance(records),
        )
    )


def _compatible(records: Iterable[PaperCandidate], lookup: dict[str, Venue]) -> bool:
    identities: set[tuple[int, str]] = set()
    for record in records:
        venue = _canonical_venue(record, lookup)
        if venue is None:
            return False
        identities.add((record.year, venue.name))
    return len(identities) == 1


def _authoritative_metadata_reason(
    records: Iterable[PaperCandidate], lookup: dict[str, Venue]
) -> ReviewReason | None:
    """Return a specific metadata error before considering evidence conflicts."""

    for record in records:
        if record.venue is None:
            return ReviewReason.MISSING_VENUE
    for record in records:
        if _canonical_venue(record, lookup) is None:
            return ReviewReason.UNKNOWN_VENUE
    return None


def _first_value(records: Iterable[PaperCandidate], field: str) -> object | None:
    for record in _ordered(records):
        value = cast(object, getattr(record, field))
        if value is not None and value != "":
            return value
    return None


def verify_group(
    group: MergedCandidate,
    *,
    venues: VenueConfig,
    catalogs: set[Catalog],
    tasks: set[str] | None = None,
    modalities: set[str] | None = None,
    today: date | None = None,
    first_seen: date | None = None,
) -> VerificationResult:
    """Promote a merged work only with compatible high-authority evidence.

    Official venue evidence always selects the canonical record over publisher,
    index, or preprint claims.  A publisher record can publish only a configured
    journal work with a DOI.  Any conflict between qualified authoritative
    sources is deliberately kept in the structured review queue.
    """

    records = _ordered(group.records)
    lookup = _venue_lookup(venues)
    effective_today = date.today() if today is None else today
    if not catalogs:
        raise ValueError("verification requires at least one classified catalog")

    reasons: list[ReviewReason] = []

    official = tuple(record for record in records if record.source_kind is SourceKind.OFFICIAL)
    qualified_official = tuple(
        record
        for record in official
        if record.claimed_status is not PublicationStatus.UNVERIFIED
        and record.evidence_url is not None
    )
    qualifying_publishers = tuple(
        record for record in records if _qualifying_publisher(record, lookup)
    )
    authoritative = qualified_official or qualifying_publishers

    if official and not qualified_official:
        reasons.append(ReviewReason.AUTHORITATIVE_STATUS_UNVERIFIED)
    if not authoritative:
        if any(record.source_kind is SourceKind.PUBLISHER for record in records):
            reasons.append(ReviewReason.PUBLISHER_EVIDENCE_NOT_QUALIFYING)
        reasons.append(ReviewReason.NO_QUALIFYING_EVIDENCE)
        return _review(records, reasons)

    authoritative_for_compatibility = qualified_official + qualifying_publishers
    metadata_reason = _authoritative_metadata_reason(authoritative_for_compatibility, lookup)
    if metadata_reason is not None:
        reasons.append(metadata_reason)
        return _review(records, reasons)
    if len(authoritative_for_compatibility) > 1 and not _compatible(
        authoritative_for_compatibility, lookup
    ):
        reasons.append(ReviewReason.CONTRADICTORY_AUTHORITATIVE_METADATA)
        return _review(records, reasons)

    preferred = _ordered(authoritative)[0]
    venue = _canonical_venue(preferred, lookup)
    assert venue is not None

    if preferred.source_kind is SourceKind.OFFICIAL:
        status = preferred.claimed_status
    else:
        status = PublicationStatus.PUBLISHED
    if status is PublicationStatus.UNVERIFIED or preferred.evidence_url is None:
        return _review(records, [ReviewReason.NO_QUALIFYING_EVIDENCE])

    paper_url = _first_value(authoritative, "paper_url")
    evidence_url = _first_value(authoritative, "evidence_url")
    assert isinstance(paper_url, HttpUrl)
    assert isinstance(evidence_url, HttpUrl)
    authors = _first_value(authoritative, "authors")
    assert isinstance(authors, list)
    doi = _first_value(authoritative, "doi") or _first_value(records, "doi")
    arxiv_id = _first_value(records, "arxiv_id")
    code_url = _first_value(records, "code_url")
    project_url = _first_value(records, "project_url")
    assert code_url is None or isinstance(code_url, HttpUrl)
    assert project_url is None or isinstance(project_url, HttpUrl)

    return VerificationResult(
        paper=Paper(
            id=paper_id(venue.name, preferred.year, preferred.title),
            title=preferred.title,
            authors=authors,
            year=preferred.year,
            venue=venue.name,
            status=status,
            catalogs=catalogs,
            tasks=set() if tasks is None else tasks,
            modalities=set() if modalities is None else modalities,
            paper_url=paper_url,
            evidence_url=evidence_url,
            code_url=code_url,
            project_url=project_url,
            doi=normalize_doi(doi) if isinstance(doi, str) else None,
            arxiv_id=arxiv_id if isinstance(arxiv_id, str) else None,
            sources={record.source for record in records},
            first_seen=effective_today if first_seen is None else first_seen,
            last_verified=effective_today,
        )
    )
