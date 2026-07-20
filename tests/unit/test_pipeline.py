from __future__ import annotations

from datetime import date
from pathlib import Path
import shutil

import pytest

from event_camera_papers.collectors.base import CollectorRegistry
from event_camera_papers.config import load_config
from event_camera_papers.models import PaperCandidate, PublicationStatus, SourceKind
from event_camera_papers.pipeline import UpdatePipeline
from event_camera_papers.repository import PaperRepository
from event_camera_papers.verification import CandidateProvenance, ReviewItem, ReviewReason


class _Collector:
    def __init__(self, name: str, records: list[PaperCandidate] | Exception) -> None:
        self.name = name
        self._records = records

    def collect(self, years: range) -> list[PaperCandidate]:
        if isinstance(self._records, Exception):
            raise self._records
        return [record for record in self._records if record.year in years]


def _candidate(
    *, source: str, source_kind: SourceKind, status: PublicationStatus
) -> PaperCandidate:
    return PaperCandidate(
        title="Event-Driven Spiking Vision",
        authors=["Ada Lovelace"],
        year=2026,
        venue="ICLR",
        abstract="A visual spiking neural network for an event camera.",
        paper_url="https://example.org/paper",
        evidence_url="https://example.org/evidence"
        if status != PublicationStatus.UNVERIFIED
        else None,
        arxiv_id="2601.00001" if source_kind == SourceKind.PREPRINT else None,
        source=source,
        source_kind=source_kind,
        claimed_status=status,
    )


def _project_root(tmp_path: Path) -> Path:
    """Create an empty canonical fixture independent of checked-in backfill data."""

    root = tmp_path / "project"
    source = Path(__file__).resolve().parents[2]
    for relative in ("config", "data"):
        shutil.copytree(source / relative, root / relative)
    (root / "data" / "papers.yml").write_text("version: 1\npapers: []\n", encoding="utf-8")
    (root / "data" / "review_queue.yml").write_text("version: 1\nitems: []\n", encoding="utf-8")
    return root


def test_pipeline_is_partial_deterministic_and_idempotent(tmp_path: Path) -> None:
    root = _project_root(tmp_path)
    config = load_config(root / "config", current_year=2026)
    repository = PaperRepository(
        root, venues=config.venues, schema_path=root / "data" / "schema.json"
    )
    registry = CollectorRegistry(
        [
            _Collector(
                "official",
                [
                    _candidate(
                        source="official",
                        source_kind=SourceKind.OFFICIAL,
                        status=PublicationStatus.ACCEPTED,
                    )
                ],
            ),
            _Collector(
                "preprint",
                [
                    _candidate(
                        source="arxiv",
                        source_kind=SourceKind.PREPRINT,
                        status=PublicationStatus.UNVERIFIED,
                    )
                ],
            ),
            _Collector("unavailable", RuntimeError("fixture source unavailable")),
        ]
    )
    pipeline = UpdatePipeline(
        config=config,
        repository=repository,
        collector_registry=registry,
        link_checker=lambda paper: [],
    )

    report = pipeline.run(2024, 2026, date(2026, 7, 17))

    assert report.status == "partial"
    assert report.added_ids == ["iclr-2026-event-driven-spiking-vision"]
    assert report.duplicate_count == 1
    assert report.review_count == 0
    assert report.metadata["source_error_count"] == 1
    assert report.source_results[-1].error == "fixture source unavailable"
    first = (repository.papers_path.read_bytes(), repository.review_queue_path.read_bytes())

    repeated = pipeline.run(2024, 2026, date(2026, 7, 17))

    assert repeated.added_ids == []
    assert repeated.updated_ids == []
    assert first == (repository.papers_path.read_bytes(), repository.review_queue_path.read_bytes())


def test_pipeline_filters_unrelated_official_papers_before_verification(tmp_path: Path) -> None:
    root = _project_root(tmp_path)
    config = load_config(root / "config", current_year=2026)
    repository = PaperRepository(
        root, venues=config.venues, schema_path=root / "data" / "schema.json"
    )
    unrelated = PaperCandidate(
        title="Language Models for Legal Text",
        authors=["Alan Turing"],
        year=2026,
        venue="ICLR",
        paper_url="https://example.org/legal-text",
        evidence_url="https://example.org/legal-evidence",
        source="official",
        source_kind=SourceKind.OFFICIAL,
        claimed_status=PublicationStatus.ACCEPTED,
    )
    pipeline = UpdatePipeline(
        config=config,
        repository=repository,
        collectors=[_Collector("official", [unrelated])],
        link_checker=lambda paper: [],
    )

    report = pipeline.run(2024, 2026, date(2026, 7, 17))

    assert report.review_count == 0
    assert repository.load() == []
    assert repository.load_review_queue() == []


def test_pipeline_reports_rejected_and_unresolved_titles_with_reasons(tmp_path: Path) -> None:
    root = _project_root(tmp_path)
    config = load_config(root / "config", current_year=2026)
    repository = PaperRepository(
        root, venues=config.venues, schema_path=root / "data" / "schema.json"
    )
    rejected = PaperCandidate(
        title="Language Models for Legal Text",
        authors=["Alan Turing"],
        year=2026,
        venue="ICLR",
        paper_url="https://example.org/rejected",
        evidence_url="https://example.org/rejected-evidence",
        source="official",
        source_kind=SourceKind.OFFICIAL,
        claimed_status=PublicationStatus.ACCEPTED,
    )
    unresolved = _candidate(
        source="arxiv", source_kind=SourceKind.PREPRINT, status=PublicationStatus.UNVERIFIED
    )
    pipeline = UpdatePipeline(
        config=config,
        repository=repository,
        collectors=[_Collector("mixed", [rejected, unresolved])],
        link_checker=lambda paper: [],
    )

    report = pipeline.run(2024, 2026, date(2026, 7, 17))

    assert report.metadata["rejected_candidates"] == [
        {"title": "Language Models for Legal Text", "reason": "out_of_scope"}
    ]
    assert report.metadata["review_items"] == [
        {"title": "Event-Driven Spiking Vision", "reason": "no_qualifying_evidence"}
    ]


@pytest.mark.parametrize(
    ("first_identifier", "second_identifier"),
    [
        ("10.1000/ABC", "https://doi.org/10.1000/abc"),
        ("arXiv:2601.00001v1", "https://arxiv.org/abs/2601.00001v2"),
    ],
)
def test_pipeline_reconciles_renamed_work_with_existing_identity(
    tmp_path: Path,
    first_identifier: str,
    second_identifier: str,
) -> None:
    root = _project_root(tmp_path)
    config = load_config(root / "config", current_year=2026)
    repository = PaperRepository(
        root, venues=config.venues, schema_path=root / "data" / "schema.json"
    )

    def official(title: str, identifier: str) -> PaperCandidate:
        identifiers: dict[str, str] = {"doi": identifier}
        if identifier.casefold().startswith("arxiv") or "arxiv.org" in identifier:
            identifiers = {"arxiv_id": identifier}
        return PaperCandidate(
            title=title,
            authors=["Ada Lovelace"],
            year=2026,
            venue="ICLR",
            abstract="A visual spiking neural network for an event camera.",
            paper_url="https://example.org/paper",
            evidence_url="https://example.org/evidence",
            source="official",
            source_kind=SourceKind.OFFICIAL,
            claimed_status=PublicationStatus.ACCEPTED,
            **identifiers,
        )

    initial_pipeline = UpdatePipeline(
        config=config,
        repository=repository,
        collectors=[_Collector("official", [official("Event Camera Tracking", first_identifier)])],
        link_checker=lambda paper: [],
    )
    initial = initial_pipeline.run(2024, 2026, date(2026, 7, 17))
    original_id = initial.added_ids[0]
    renamed_pipeline = UpdatePipeline(
        config=config,
        repository=repository,
        collectors=[
            _Collector(
                "official",
                [official("Event Camera Tracking with Spikes", second_identifier)],
            )
        ],
        link_checker=lambda paper: [],
    )

    report = renamed_pipeline.run(2024, 2026, date(2026, 7, 17))

    assert report.added_ids == []
    assert report.updated_ids == [original_id]
    assert [paper.id for paper in repository.load()] == [original_id]
    assert len(repository.load()) == 1


@pytest.mark.parametrize(
    ("review_identifier", "public_identifier"),
    [
        ("10.1000/ABC", "https://doi.org/10.1000/abc"),
        ("arXiv:2601.00001v1", "https://arxiv.org/abs/2601.00001v2"),
    ],
)
def test_pipeline_removes_renamed_review_item_when_public_identity_matches(
    tmp_path: Path,
    review_identifier: str,
    public_identifier: str,
) -> None:
    root = _project_root(tmp_path)
    config = load_config(root / "config", current_year=2026)
    repository = PaperRepository(
        root, venues=config.venues, schema_path=root / "data" / "schema.json"
    )
    identifiers: dict[str, str] = {"doi": review_identifier}
    if review_identifier.casefold().startswith("arxiv"):
        identifiers = {"arxiv_id": review_identifier}
    review_record = PaperCandidate(
        title="Event Camera Tracking Preprint",
        authors=["Ada Lovelace"],
        year=2026,
        venue="ICLR",
        abstract="A visual spiking neural network for an event camera.",
        paper_url="https://example.org/preprint",
        source="arxiv",
        source_kind=SourceKind.PREPRINT,
        **identifiers,
    )
    repository.save_all(
        [],
        [
            ReviewItem(
                title=review_record.title,
                records=(review_record,),
                reasons=(ReviewReason.NO_QUALIFYING_EVIDENCE,),
                provenance=(
                    CandidateProvenance(
                        source="arxiv",
                        source_kind=SourceKind.PREPRINT,
                        claimed_status=PublicationStatus.UNVERIFIED,
                        venue="ICLR",
                        year=2026,
                    ),
                ),
            )
        ],
    )
    public_identifiers: dict[str, str] = {"doi": public_identifier}
    if "arxiv.org" in public_identifier:
        public_identifiers = {"arxiv_id": public_identifier}
    public_record = PaperCandidate(
        title="Event Camera Tracking with Spikes",
        authors=["Ada Lovelace"],
        year=2026,
        venue="ICLR",
        abstract="A visual spiking neural network for an event camera.",
        paper_url="https://example.org/official",
        evidence_url="https://example.org/evidence",
        source="official",
        source_kind=SourceKind.OFFICIAL,
        claimed_status=PublicationStatus.ACCEPTED,
        **public_identifiers,
    )
    pipeline = UpdatePipeline(
        config=config,
        repository=repository,
        collectors=[_Collector("official", [public_record])],
        link_checker=lambda paper: [],
    )

    report = pipeline.run(2024, 2026, date(2026, 7, 17))
    first = (repository.papers_path.read_bytes(), repository.review_queue_path.read_bytes())
    repeated = pipeline.run(2024, 2026, date(2026, 7, 17))

    assert report.review_count == 0
    assert repository.load_review_queue() == []
    assert repeated.added_ids == []
    assert repeated.updated_ids == []
    assert first == (repository.papers_path.read_bytes(), repository.review_queue_path.read_bytes())


def test_pipeline_keeps_unrelated_fuzzy_review_item(tmp_path: Path) -> None:
    root = _project_root(tmp_path)
    config = load_config(root / "config", current_year=2026)
    repository = PaperRepository(
        root, venues=config.venues, schema_path=root / "data" / "schema.json"
    )
    review_record = PaperCandidate(
        title="Event Camera Tracking Benchmark",
        authors=["Bob Example"],
        year=2024,
        venue="ICLR",
        abstract="A visual spiking neural network for an event camera.",
        paper_url="https://example.org/old-preprint",
        source="arxiv",
        source_kind=SourceKind.PREPRINT,
    )
    review = ReviewItem(
        title=review_record.title,
        records=(review_record,),
        reasons=(ReviewReason.NO_QUALIFYING_EVIDENCE,),
        provenance=(
            CandidateProvenance(
                source="arxiv",
                source_kind=SourceKind.PREPRINT,
                claimed_status=PublicationStatus.UNVERIFIED,
                venue="ICLR",
                year=2024,
            ),
        ),
    )
    repository.save_all([], [review])
    public_record = PaperCandidate(
        title="Event Camera Tracking with Spikes",
        authors=["Ada Lovelace"],
        year=2026,
        venue="ICLR",
        abstract="A visual spiking neural network for an event camera.",
        paper_url="https://example.org/official",
        evidence_url="https://example.org/evidence",
        source="official",
        source_kind=SourceKind.OFFICIAL,
        claimed_status=PublicationStatus.ACCEPTED,
    )
    pipeline = UpdatePipeline(
        config=config,
        repository=repository,
        collectors=[_Collector("official", [public_record])],
        link_checker=lambda paper: [],
    )

    report = pipeline.run(2024, 2026, date(2026, 7, 17))

    assert report.review_count == 1
    assert repository.load_review_queue() == [review]
