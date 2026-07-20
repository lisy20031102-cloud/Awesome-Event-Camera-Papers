from datetime import date

from pydantic import HttpUrl

from event_camera_papers.config import load_config
from event_camera_papers.deduplication import MergedCandidate
from event_camera_papers.models import Catalog, PaperCandidate, PublicationStatus, SourceKind
from event_camera_papers.verification import ReviewReason, VerificationResult, verify_group


ROOT = __import__("pathlib").Path(__file__).parents[2]


def candidate(
    *,
    source: str,
    source_kind: SourceKind,
    status: PublicationStatus = PublicationStatus.UNVERIFIED,
    year: int = 2025,
    venue: str | None = "CVPR",
    doi: str | None = None,
) -> PaperCandidate:
    return PaperCandidate(
        title="Event Vision with Spikes",
        authors=["Ada Lovelace"],
        year=year,
        venue=venue,
        paper_url=HttpUrl(f"https://example.org/{source}"),
        evidence_url=HttpUrl(f"https://evidence.example.org/{source}"),
        doi=doi,
        source=source,
        source_kind=source_kind,
        claimed_status=status,
    )


def verified(group: MergedCandidate) -> VerificationResult:
    config = load_config(ROOT / "config", current_year=2026)
    return verify_group(
        group,
        venues=config.venues,
        catalogs={Catalog.EVENT_CAMERA},
        today=date(2026, 7, 17),
    )


def test_official_evidence_outranks_arxiv_claim() -> None:
    result = verified(
        MergedCandidate(
            records=(
                candidate(
                    source="arxiv",
                    source_kind=SourceKind.PREPRINT,
                    status=PublicationStatus.PUBLISHED,
                    venue="NeurIPS",
                ),
                candidate(
                    source="cvf",
                    source_kind=SourceKind.OFFICIAL,
                    status=PublicationStatus.ACCEPTED,
                    venue="CVPR",
                ),
            )
        )
    )

    assert result.paper is not None
    assert result.paper.status is PublicationStatus.ACCEPTED
    assert result.paper.venue == "CVPR"
    assert result.paper.evidence_url == HttpUrl("https://evidence.example.org/cvf")


def test_crossref_doi_in_allowed_journal_becomes_published() -> None:
    result = verified(
        MergedCandidate(
            records=(
                candidate(
                    source="crossref",
                    source_kind=SourceKind.PUBLISHER,
                    status=PublicationStatus.PUBLISHED,
                    venue="Nature Communications",
                    doi="10.1038/s41467-025-12345-6",
                ),
            )
        )
    )

    assert result.paper is not None
    assert result.paper.status is PublicationStatus.PUBLISHED
    assert result.paper.doi == "10.1038/s41467-025-12345-6"


def test_unverified_candidate_stays_in_structured_review_queue() -> None:
    result = verified(
        MergedCandidate(records=(candidate(source="arxiv", source_kind=SourceKind.PREPRINT),))
    )

    assert result.paper is None
    assert result.review is not None
    assert ReviewReason.NO_QUALIFYING_EVIDENCE in result.review.reasons
    assert result.review.records[0].source == "arxiv"


def test_official_evidence_without_venue_has_missing_venue_reason() -> None:
    result = verified(
        MergedCandidate(
            records=(
                candidate(
                    source="official-list",
                    source_kind=SourceKind.OFFICIAL,
                    status=PublicationStatus.ACCEPTED,
                    venue=None,
                ),
            )
        )
    )

    assert result.paper is None
    assert result.review is not None
    assert result.review.reasons == (ReviewReason.MISSING_VENUE,)


def test_official_evidence_with_unknown_venue_has_unknown_venue_reason() -> None:
    result = verified(
        MergedCandidate(
            records=(
                candidate(
                    source="official-list",
                    source_kind=SourceKind.OFFICIAL,
                    status=PublicationStatus.ACCEPTED,
                    venue="Unconfigured Vision Venue",
                ),
            )
        )
    )

    assert result.paper is None
    assert result.review is not None
    assert result.review.reasons == (ReviewReason.UNKNOWN_VENUE,)


def test_contradictory_official_year_or_venue_stays_in_review() -> None:
    result = verified(
        MergedCandidate(
            records=(
                candidate(
                    source="cvf",
                    source_kind=SourceKind.OFFICIAL,
                    status=PublicationStatus.ACCEPTED,
                    venue="CVPR",
                    year=2025,
                ),
                candidate(
                    source="openreview",
                    source_kind=SourceKind.OFFICIAL,
                    status=PublicationStatus.ACCEPTED,
                    venue="ICLR",
                    year=2026,
                ),
            )
        )
    )

    assert result.paper is None
    assert result.review is not None
    assert ReviewReason.CONTRADICTORY_AUTHORITATIVE_METADATA in result.review.reasons
