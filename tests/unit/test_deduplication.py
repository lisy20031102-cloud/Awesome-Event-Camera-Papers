from itertools import permutations

import pytest
from pydantic import HttpUrl

from event_camera_papers.deduplication import merge_candidates, same_work
from event_camera_papers.models import PaperCandidate, PublicationStatus, SourceKind


def candidate(
    title: str,
    *,
    doi: str | None = None,
    arxiv_id: str | None = None,
    source: str = "arxiv",
    authors: list[str] | None = None,
    year: int = 2025,
    abstract: str | None = None,
    evidence_url: str | None = None,
    code_url: str | None = None,
    source_kind: SourceKind = SourceKind.PREPRINT,
    claimed_status: PublicationStatus = PublicationStatus.UNVERIFIED,
) -> PaperCandidate:
    return PaperCandidate(
        title=title,
        authors=[] if authors is None else authors,
        year=year,
        abstract=abstract,
        paper_url=HttpUrl(f"https://example.org/{source}"),
        evidence_url=HttpUrl(evidence_url) if evidence_url else None,
        code_url=HttpUrl(code_url) if code_url else None,
        doi=doi,
        arxiv_id=arxiv_id,
        source=source,
        source_kind=source_kind,
        claimed_status=claimed_status,
    )


def test_duplicate_doi_merges_sources() -> None:
    merged = merge_candidates(
        [
            candidate("EventGPT", doi="10.1000/event", source="crossref"),
            candidate("EventGPT: Event Stream Understanding", doi="10.1000/event", source="arxiv"),
        ]
    )

    assert len(merged) == 1
    assert {item.source for item in merged[0].records} == {"crossref", "arxiv"}


def test_same_work_prioritizes_normalized_identifiers_and_title() -> None:
    assert same_work(
        candidate("Unrelated", doi="https://doi.org/10.1000/ABC"),
        candidate("Still unrelated", doi="doi:10.1000/abc"),
        threshold=100,
    )
    assert same_work(
        candidate("First", arxiv_id="https://arxiv.org/abs/2501.12345v2"),
        candidate("Second", arxiv_id="arXiv:2501.12345"),
        threshold=100,
    )
    assert same_work(candidate("EventGPT: Vision!"), candidate("eventgpt vision"), threshold=100)


def test_fuzzy_match_requires_compatible_year_and_authors() -> None:
    left = candidate("Event Camera Object Tracking with Spiking Networks", authors=["Ada Lovelace"])

    assert same_work(
        left,
        candidate(
            "Spiking Networks for Object Tracking with Event Cameras",
            authors=["Ada Lovelace"],
            year=2026,
        ),
        threshold=90,
    )
    assert not same_work(
        left,
        candidate(
            "Spiking Networks for Object Tracking with Event Cameras",
            authors=["Grace Hopper"],
        ),
        threshold=90,
    )
    assert not same_work(
        left,
        candidate(
            "Spiking Networks for Object Tracking with Event Cameras",
            authors=["Ada Lovelace"],
            year=2027,
        ),
        threshold=90,
    )


@pytest.mark.parametrize(
    "records",
    list(
        permutations(
            (
                candidate(
                    "EventGPT", doi="10.1000/event", source="crossref", authors=["Ada Lovelace"]
                ),
                candidate(
                    "EventGPT: Event Stream Understanding",
                    doi="10.1000/event",
                    source="arxiv",
                    authors=["Ada Lovelace"],
                ),
                candidate("eventgpt", source="openalex", authors=["Ada Lovelace"]),
            )
        )
    ),
)
def test_merge_candidates_is_deterministic_across_input_permutations(
    records: tuple[PaperCandidate, ...],
) -> None:
    merged = merge_candidates(records)

    assert [item.model_dump(mode="json") for item in merged] == [
        {
            "records": [
                candidate(
                    "EventGPT", doi="10.1000/event", source="crossref", authors=["Ada Lovelace"]
                ).model_dump(mode="json"),
                candidate("eventgpt", source="openalex", authors=["Ada Lovelace"]).model_dump(
                    mode="json"
                ),
                candidate(
                    "EventGPT: Event Stream Understanding",
                    doi="10.1000/event",
                    source="arxiv",
                    authors=["Ada Lovelace"],
                ).model_dump(mode="json"),
            ]
        }
    ]


@pytest.mark.parametrize(
    "records",
    list(
        permutations(
            (
                candidate(
                    "EventGPT",
                    source="archive",
                    authors=["Ada Lovelace"],
                    abstract="Beta abstract",
                    evidence_url="https://example.org/evidence-b",
                    code_url="https://example.org/code-b",
                    source_kind=SourceKind.INDEX,
                    claimed_status=PublicationStatus.ACCEPTED,
                ),
                candidate(
                    "EventGPT",
                    source="archive",
                    authors=["Ada Lovelace"],
                    abstract="Alpha abstract",
                    evidence_url="https://example.org/evidence-a",
                    code_url="https://example.org/code-a",
                    source_kind=SourceKind.OFFICIAL,
                    claimed_status=PublicationStatus.PUBLISHED,
                ),
                candidate(
                    "EventGPT",
                    source="archive",
                    authors=["Ada Lovelace"],
                    abstract=None,
                    evidence_url=None,
                    code_url=None,
                    source_kind=SourceKind.PREPRINT,
                    claimed_status=PublicationStatus.UNVERIFIED,
                ),
            )
        )
    ),
)
def test_merge_order_uses_every_serialized_candidate_field(
    records: tuple[PaperCandidate, ...],
) -> None:
    merged = merge_candidates(records)

    assert [item.model_dump(mode="json") for item in merged] == [
        {
            "records": [
                candidate(
                    "EventGPT",
                    source="archive",
                    authors=["Ada Lovelace"],
                    abstract=None,
                    evidence_url=None,
                    code_url=None,
                    source_kind=SourceKind.PREPRINT,
                    claimed_status=PublicationStatus.UNVERIFIED,
                ).model_dump(mode="json"),
                candidate(
                    "EventGPT",
                    source="archive",
                    authors=["Ada Lovelace"],
                    abstract="Alpha abstract",
                    evidence_url="https://example.org/evidence-a",
                    code_url="https://example.org/code-a",
                    source_kind=SourceKind.OFFICIAL,
                    claimed_status=PublicationStatus.PUBLISHED,
                ).model_dump(mode="json"),
                candidate(
                    "EventGPT",
                    source="archive",
                    authors=["Ada Lovelace"],
                    abstract="Beta abstract",
                    evidence_url="https://example.org/evidence-b",
                    code_url="https://example.org/code-b",
                    source_kind=SourceKind.INDEX,
                    claimed_status=PublicationStatus.ACCEPTED,
                ).model_dump(mode="json"),
            ]
        }
    ]
