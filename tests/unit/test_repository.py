from datetime import date
from pathlib import Path

import pytest
from pydantic import HttpUrl

from event_camera_papers.config import load_config
from event_camera_papers.models import (
    Catalog,
    Paper,
    PaperCandidate,
    PublicationStatus,
    SourceKind,
)
from event_camera_papers.repository import PaperRepository, SchemaValidationError
from event_camera_papers.verification import CandidateProvenance, ReviewItem, ReviewReason


def make_paper(*, title: str, year: int, venue: str) -> Paper:
    return Paper(
        id=f"{venue.lower()}-{year}-{title.lower().replace(' ', '-')}",
        title=title,
        authors=["Ada Lovelace"],
        year=year,
        venue=venue,
        status=PublicationStatus.PUBLISHED,
        catalogs={Catalog.EVENT_CAMERA},
        tasks={"tracking", "detection"},
        paper_url=HttpUrl(f"https://example.org/{title}"),
        evidence_url=HttpUrl(f"https://evidence.example.org/{title}"),
        first_seen=date(2025, 1, 1),
        last_verified=date(2025, 1, 2),
    )


def repository(tmp_path: Path) -> PaperRepository:
    root = Path(__file__).parents[2]
    config = load_config(root / "config", current_year=2026)
    return PaperRepository(tmp_path, venues=config.venues)


def test_repository_sorts_and_serializes_deterministically(tmp_path: Path) -> None:
    repo = repository(tmp_path)
    repo.save(
        [
            make_paper(title="Zeta", year=2025, venue="ICLR"),
            make_paper(title="Beta", year=2026, venue="NeurIPS"),
            make_paper(title="Alpha", year=2026, venue="CVPR"),
        ]
    )

    text = (tmp_path / "data" / "papers.yml").read_text(encoding="utf-8")
    assert text.index("title: Alpha") < text.index("title: Beta") < text.index("title: Zeta")
    assert "  tasks:\n  - detection\n  - tracking" in text
    assert [paper.title for paper in repo.load()] == ["Alpha", "Beta", "Zeta"]


def test_invalid_data_does_not_replace_existing_file(tmp_path: Path) -> None:
    repo = repository(tmp_path)
    repo.save([make_paper(title="Stable", year=2025, venue="CVPR")])
    path = tmp_path / "data" / "papers.yml"
    before = path.read_text(encoding="utf-8")

    invalid = make_paper(title="Invalid", year=2025, venue="Unknown Venue")
    with pytest.raises(SchemaValidationError):
        repo.save([invalid])

    assert path.read_text(encoding="utf-8") == before


def test_repository_rejects_duplicate_stable_ids_without_replacing_data(tmp_path: Path) -> None:
    repo = repository(tmp_path)
    original = make_paper(title="Stable", year=2025, venue="CVPR")
    repo.save([original])
    before = repo.papers_path.read_bytes()
    duplicate = original.model_copy(update={"title": "Different work"})

    with pytest.raises(SchemaValidationError, match=r"papers\[1\]\.id: duplicate stable id"):
        repo.save([original, duplicate])

    assert repo.papers_path.read_bytes() == before


def test_replace_failure_does_not_truncate_existing_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = repository(tmp_path)
    repo.save([make_paper(title="Stable", year=2025, venue="CVPR")])
    path = tmp_path / "data" / "papers.yml"
    before = path.read_text(encoding="utf-8")

    def fail_replace(_: Path, __: Path) -> None:
        raise OSError("disk failure")

    monkeypatch.setattr("event_camera_papers.repository.os.replace", fail_replace)
    with pytest.raises(OSError, match="disk failure"):
        repo.save([make_paper(title="New", year=2026, venue="CVPR")])

    assert path.read_text(encoding="utf-8") == before


def review_item(year: int) -> ReviewItem:
    candidate = PaperCandidate(
        title="Same unresolved work",
        authors=["Ada Lovelace"],
        year=year,
        venue=None,
        paper_url=HttpUrl(f"https://example.org/arxiv-{year}"),
        source="arxiv",
        source_kind=SourceKind.PREPRINT,
    )
    return ReviewItem(
        title="Same unresolved work",
        records=(candidate,),
        reasons=(ReviewReason.NO_QUALIFYING_EVIDENCE,),
        provenance=(
            CandidateProvenance(
                source="arxiv",
                source_kind=SourceKind.PREPRINT,
                claimed_status=PublicationStatus.UNVERIFIED,
                venue=None,
                year=year,
            ),
        ),
    )


def test_review_queue_uses_total_order_when_primary_fields_tie(tmp_path: Path) -> None:
    repo = repository(tmp_path)
    older = review_item(2024)
    newer = review_item(2025)

    repo.save_review_queue([older, newer])
    forward = repo.review_queue_path.read_text(encoding="utf-8")
    repo.save_review_queue([newer, older])
    backward = repo.review_queue_path.read_text(encoding="utf-8")

    assert forward == backward
    assert forward.index("year: 2024") < forward.index("year: 2025")


def test_save_all_validates_both_payloads_before_replacing_either_file(tmp_path: Path) -> None:
    repo = repository(tmp_path)
    repo.save_all([make_paper(title="Stable", year=2025, venue="CVPR")], [review_item(2025)])
    before = (repo.papers_path.read_bytes(), repo.review_queue_path.read_bytes())
    invalid = make_paper(title="Invalid", year=2026, venue="Unknown Venue")

    with pytest.raises(SchemaValidationError):
        repo.save_all([invalid], [review_item(2026)])

    assert before == (repo.papers_path.read_bytes(), repo.review_queue_path.read_bytes())


def test_save_all_rolls_back_first_replacement_when_second_replace_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = repository(tmp_path)
    repo.save_all([make_paper(title="Stable", year=2025, venue="CVPR")], [review_item(2025)])
    before = (repo.papers_path.read_bytes(), repo.review_queue_path.read_bytes())
    original_replace = __import__("os").replace
    replacements = 0

    def fail_second_replace(source: Path, destination: Path) -> None:
        nonlocal replacements
        replacements += 1
        if replacements == 2:
            raise OSError("second replacement failed")
        original_replace(source, destination)

    monkeypatch.setattr("event_camera_papers.repository.os.replace", fail_second_replace)
    with pytest.raises(OSError, match="second replacement failed"):
        repo.save_all([make_paper(title="New", year=2026, venue="CVPR")], [review_item(2026)])

    assert before == (repo.papers_path.read_bytes(), repo.review_queue_path.read_bytes())


@pytest.mark.parametrize("field", ["catalogs", "records", "reasons", "provenance"])
def test_schema_rejects_required_empty_collections(tmp_path: Path, field: str) -> None:
    repo = repository(tmp_path)
    if field == "catalogs":
        payload = {
            "version": 1,
            "papers": [make_paper(title="Stable", year=2025, venue="CVPR").model_dump(mode="json")],
        }
        payload["papers"][0][field] = []
    else:
        payload = {"version": 1, "items": [review_item(2025).model_dump(mode="json")]}
        payload["items"][0][field] = []

    with pytest.raises(SchemaValidationError, match=field):
        repo._validate(payload)
