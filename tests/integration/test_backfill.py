"""Acceptance checks for the reviewed initial paper catalog."""

from __future__ import annotations

from datetime import date
import importlib.util
from pathlib import Path
import shutil
import sys
from urllib.parse import urlsplit

from pydantic import HttpUrl
import yaml

from event_camera_papers.config import load_config
from event_camera_papers.models import (
    Catalog,
    Paper,
    PaperCandidate,
    PublicationStatus,
    SourceKind,
    UpdateReport,
)
from event_camera_papers.repository import PaperRepository
from event_camera_papers.rendering import render_readmes
from event_camera_papers.verification import CandidateProvenance, ReviewItem, ReviewReason


ROOT = Path(__file__).parents[2]
SPEC = importlib.util.spec_from_file_location("backfill_for_test", ROOT / "scripts" / "backfill.py")
assert SPEC is not None and SPEC.loader is not None
backfill = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = backfill
SPEC.loader.exec_module(backfill)


def _papers():
    config = load_config(ROOT / "config", current_year=2026)
    return PaperRepository(ROOT, venues=config.venues).load(), config


def test_bounded_seed_manifest_is_the_exact_audit_source_of_truth() -> None:
    """Every checked-in bootstrap record is an explicit official inclusion decision."""

    payload = yaml.safe_load(backfill.AUDIT_MANIFEST.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 1
    assert payload["coverage"] == "bounded_seed"
    assert payload["generated_at"] == "2026-07-17"
    assert [source["url"] for source in payload["sources"]] == [
        backfill.CVF_LISTINGS[2024],
        backfill.CVF_LISTINGS[2025],
        backfill.CVF_LISTINGS[2026],
    ]

    included = [entry for entry in payload["entries"] if entry["include"]]
    assert len(included) == len(backfill.FALLBACK_SEEDS) == 45
    seeds_by_title = {seed.title: seed for seed in backfill.FALLBACK_SEEDS}
    papers, _ = _papers()
    papers_by_title = {paper.title: paper for paper in papers}
    for entry in included:
        seed = seeds_by_title[entry["title"]]
        paper = papers_by_title[entry["title"]]
        assert tuple(entry["authors"]) == seed.authors == tuple(paper.authors)
        assert entry["year"] == seed.year == paper.year
        assert entry["official_url"] == seed.url == str(paper.paper_url) == str(paper.evidence_url)
        assert set(entry["catalogs"]) == {catalog.value for catalog in paper.catalogs}
        assert set(entry["tasks"]) == paper.tasks
        assert entry["modalities"] == sorted(paper.modalities)
        assert entry["reason"].startswith("included:")
        parsed = urlsplit(entry["official_url"])
        assert parsed.scheme == "https"
        assert parsed.hostname == "openaccess.thecvf.com"
        assert parsed.path.startswith(f"/content/CVPR{entry['year']}/html/")
        assert parsed.path.endswith(f"_CVPR_{entry['year']}_paper.html")

    assert {paper.year: 0 for paper in papers} == {2024: 0, 2025: 0, 2026: 0}
    assert {year: sum(paper.year == year for paper in papers) for year in (2024, 2025, 2026)} == {
        2024: 8,
        2025: 15,
        2026: 22,
    }
    assert sum(Catalog.EVENT_CAMERA in paper.catalogs for paper in papers) == 34
    assert sum(Catalog.VISUAL_SNN in paper.catalogs for paper in papers) == 14
    report = (ROOT / "reports" / "monthly" / "2026-07-initial-backfill.md").read_text(
        encoding="utf-8"
    )
    assert "bounded seed" in report
    assert "| Event Camera catalog memberships | 34 |" in report
    assert "| Visual SNN catalog memberships | 14 |" in report
    assert "| Dual-catalog papers | 3 |" in report


def test_initial_backfill_has_only_verified_unique_public_records() -> None:
    """The public initial dataset must be evidence-backed and in scope."""

    papers, _ = _papers()
    assert papers, "the initial verified catalog must not be empty"
    assert {paper.year for paper in papers} == {2024, 2025, 2026}
    assert {Catalog.EVENT_CAMERA, Catalog.VISUAL_SNN} <= set().union(
        *(paper.catalogs for paper in papers)
    )
    assert all(2024 <= paper.year <= 2026 for paper in papers)
    assert all(
        paper.status in {PublicationStatus.ACCEPTED, PublicationStatus.PUBLISHED}
        for paper in papers
    )
    assert all(paper.evidence_url is not None for paper in papers)
    assert all(paper.first_seen <= paper.last_verified <= date(2026, 7, 17) for paper in papers)

    identities = [
        (paper.doi or paper.arxiv_id or " ".join(paper.title.casefold().split()))
        for paper in papers
    ]
    assert len(identities) == len(set(identities))


def test_every_catalog_membership_is_rendered_in_both_indexes() -> None:
    """Generated English and Chinese indexes must include each relevant paper."""

    papers, config = _papers()
    outputs = render_readmes(
        papers,
        report=UpdateReport(run_date=date(2026, 7, 17), status="success"),
        config=config,
    )
    english = outputs[Path("README.md")]
    chinese = outputs[Path("README.zh-CN.md")]
    for paper in papers:
        paper_url = str(paper.paper_url)
        if Catalog.EVENT_CAMERA in paper.catalogs:
            assert paper_url in english.split("## Visual SNN Papers", maxsplit=1)[0]
            assert paper_url in chinese.split("## 视觉 SNN 论文", maxsplit=1)[0]
        if Catalog.VISUAL_SNN in paper.catalogs:
            assert paper_url in english.split("## Visual SNN Papers", maxsplit=1)[1]
            assert paper_url in chinese.split("## 视觉 SNN 论文", maxsplit=1)[1]


def test_safe_backfill_preserves_custom_papers_reviews_and_is_idempotent(tmp_path: Path) -> None:
    """A bootstrap rerun can enrich the catalog but cannot delete local curation."""

    root = tmp_path / "project"
    for relative in ("config", "data"):
        shutil.copytree(ROOT / relative, root / relative)
    (root / "data" / "papers.yml").write_text("version: 1\npapers: []\n", encoding="utf-8")
    (root / "data" / "review_queue.yml").write_text("version: 1\nitems: []\n", encoding="utf-8")
    config = load_config(root / "config", current_year=2026)
    repository = PaperRepository(
        root, venues=config.venues, schema_path=root / "data" / "schema.json"
    )
    custom = Paper(
        id="local-custom-record",
        title="Locally Curated Event Camera Paper",
        authors=["Local Curator"],
        year=2025,
        venue="CVPR",
        status=PublicationStatus.PUBLISHED,
        catalogs={Catalog.EVENT_CAMERA},
        paper_url=HttpUrl("https://example.org/custom-paper"),
        evidence_url=HttpUrl("https://example.org/custom-evidence"),
        sources={"manual"},
        first_seen=date(2025, 1, 1),
        last_verified=date(2026, 1, 1),
    )
    unresolved = PaperCandidate(
        title="Unresolved Event Candidate",
        year=2026,
        venue="CVPR",
        paper_url=HttpUrl("https://example.org/unresolved"),
        source="arxiv",
        source_kind=SourceKind.PREPRINT,
    )
    review = ReviewItem(
        title=unresolved.title,
        records=(unresolved,),
        reasons=(ReviewReason.NO_QUALIFYING_EVIDENCE,),
        provenance=(
            CandidateProvenance(
                source="arxiv",
                source_kind=SourceKind.PREPRINT,
                claimed_status=PublicationStatus.UNVERIFIED,
                venue="CVPR",
                year=2026,
            ),
        ),
    )
    repository.save_all([custom], [review])

    first = backfill.write_catalog(root)
    assert next(paper for paper in first if paper.title == custom.title).id == custom.id
    assert repository.load_review_queue() == [review]
    before = (repository.papers_path.read_bytes(), repository.review_queue_path.read_bytes())
    second = backfill.write_catalog(root)
    assert len(second) == len(first)
    assert before == (
        repository.papers_path.read_bytes(),
        repository.review_queue_path.read_bytes(),
    )
