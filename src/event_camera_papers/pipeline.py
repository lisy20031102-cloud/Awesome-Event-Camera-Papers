"""Dependency-injected orchestration for deterministic paper curation."""

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from importlib import import_module
import json
from pathlib import Path
from typing import Protocol, cast

from event_camera_papers.classification import ClassificationResult, classify_candidate
from event_camera_papers.collectors.base import Collector, CollectorRegistry
from event_camera_papers.config import AppConfig, KeywordConfig
from event_camera_papers.deduplication import MergedCandidate, merge_candidates, same_work
from event_camera_papers.linkcheck import LinkCheck, check_links
from event_camera_papers.models import (
    Catalog,
    Paper,
    PaperCandidate,
    SourceKind,
    UpdateReport,
)
from event_camera_papers.normalization import normalize_title
from event_camera_papers.repository import PaperRepository
from event_camera_papers.verification import (
    CandidateProvenance,
    ReviewItem,
    ReviewReason,
    VerificationResult,
    verify_group,
)


class Renderer(Protocol):
    """A small seam for Task 9's deterministic README renderer."""

    def __call__(
        self,
        root: Path,
        papers: Sequence[Paper],
        report: UpdateReport,
        config: AppConfig,
    ) -> Mapping[Path, str]: ...


Classifier = Callable[[PaperCandidate, KeywordConfig], ClassificationResult]
LinkChecker = Callable[[Paper], Iterable[LinkCheck]]


@dataclass(frozen=True)
class _ClassifiedGroup:
    group: MergedCandidate
    catalogs: set[Catalog]
    tasks: set[str]
    modalities: set[str]


def _default_renderer(
    root: Path,
    papers: Sequence[Paper],
    report: UpdateReport,
    config: AppConfig,
) -> Mapping[Path, str]:
    """Delegate to Task 9 once it exists; until then rendering is a no-op.

    The orchestration layer deliberately owns file replacement while Task 9 owns
    template contents.  This keeps `render` useful before templates are added
    and lets generated-file validation become active without a CLI redesign.
    """

    try:
        module = import_module("event_camera_papers.rendering")
    except ModuleNotFoundError as error:
        if error.name == "event_camera_papers.rendering":
            return {}
        raise
    render_readmes = cast(
        Callable[[Sequence[Paper], UpdateReport, AppConfig], Mapping[Path, str]],
        getattr(module, "render_readmes"),
    )
    return render_readmes(papers, report, config)


def _review_identity(item: ReviewItem) -> str:
    return json.dumps(item.model_dump(mode="json"), ensure_ascii=False, sort_keys=True)


class UpdatePipeline:
    """Run collection through persistence without coupling to live HTTP.

    Callers inject collectors, repository, and link checking in tests or offline
    operation.  A collector exception is represented in ``UpdateReport`` and
    never prevents healthy sources from being curated.
    """

    def __init__(
        self,
        *,
        config: AppConfig,
        repository: PaperRepository,
        collector_registry: CollectorRegistry | None = None,
        collectors: Iterable[Collector] | None = None,
        classifier: Classifier = classify_candidate,
        link_checker: LinkChecker | None = check_links,
        renderer: Renderer = _default_renderer,
    ) -> None:
        if collector_registry is not None and collectors is not None:
            raise ValueError("provide collector_registry or collectors, not both")
        if collector_registry is None:
            collector_registry = CollectorRegistry(collectors or ())
        self.config = config
        self.repository = repository
        self._collectors = collector_registry
        self._classifier = classifier
        self._link_checker = link_checker
        self._renderer = renderer

    def run(
        self,
        start_year: int,
        end_year: int,
        today: date | None = None,
    ) -> UpdateReport:
        """Collect, classify, verify, diagnose, validate, and atomically persist.

        The two YAML files are untouched when their canonical values are
        unchanged, which makes same-input reruns byte-for-byte idempotent.
        """

        self._validate_years(start_year, end_year)
        run_date = date.today() if today is None else today
        existing_papers = self.repository.load()
        existing_reviews = self.repository.load_review_queue()
        source_results = self._collectors.collect(range(start_year, end_year + 1))
        source_errors = [result for result in source_results if result.error is not None]
        candidates = [candidate for result in source_results for candidate in result.candidates]

        classified_groups = self._classify_and_deduplicate(candidates)
        groups = [group for group in classified_groups if group.catalogs]
        rejected_candidates = self._rejected_details(classified_groups)
        papers_by_id = {paper.id: paper for paper in existing_papers}
        incoming_reviews: list[ReviewItem] = []
        added_ids: set[str] = set()
        updated_ids: set[str] = set()

        for classified in groups:
            decision = self._verify(classified, run_date)
            if decision.paper is None:
                assert decision.review is not None
                incoming_reviews.append(decision.review)
                continue

            paper = decision.paper
            matches = self._existing_matches(paper, papers_by_id)
            if not matches:
                # ``paper.id`` is a human-readable stable key, so a slug
                # collision must never silently replace a different work.
                collision = papers_by_id.get(paper.id)
                if collision is not None:
                    incoming_reviews.append(
                        ReviewItem(
                            title=paper.title,
                            records=classified.group.records,
                            reasons=(ReviewReason.STABLE_ID_COLLISION,),
                            provenance=tuple(
                                CandidateProvenance(
                                    source=record.source,
                                    source_kind=record.source_kind,
                                    claimed_status=record.claimed_status,
                                    evidence_url=record.evidence_url,
                                    venue=record.venue,
                                    year=record.year,
                                )
                                for record in classified.group.records
                            ),
                        )
                    )
                    continue
                papers_by_id[paper.id] = paper
                added_ids.add(paper.id)
                continue

            stable = matches[0]
            for duplicate in matches[1:]:
                stable = self._combine_existing(stable, duplicate)
                del papers_by_id[duplicate.id]
            merged = self._merge_existing(stable, paper).model_copy(update={"id": stable.id})
            if merged != stable or len(matches) > 1:
                papers_by_id[stable.id] = merged
                updated_ids.add(stable.id)

        final_papers = list(papers_by_id.values())
        final_reviews = self._merge_reviews(existing_reviews, incoming_reviews, final_papers)
        broken = self._check_links(final_papers)

        # Repository writes validate against both its JSON Schema and Pydantic
        # model contract before replacing either canonical file.
        if existing_papers != final_papers or existing_reviews != final_reviews:
            self.repository.save_all(final_papers, final_reviews)

        return UpdateReport(
            run_date=run_date,
            status="partial" if source_errors else "success",
            added_ids=sorted(added_ids),
            updated_ids=sorted(updated_ids),
            duplicate_count=sum(len(group.group.records) - 1 for group in groups),
            review_count=len(final_reviews),
            source_results=source_results,
            broken_links=broken,
            metadata={
                "candidate_count": len(candidates),
                "source_error_count": len(source_errors),
                "verified_count": len(final_papers),
                "rejected_candidates": rejected_candidates,
                "review_items": self._review_details(final_reviews),
            },
        )

    def render(
        self, report: UpdateReport | None = None, *, write: bool = True
    ) -> Mapping[Path, str]:
        """Render current canonical data without collecting from any source."""

        papers = self.repository.load()
        effective_report = report or UpdateReport(run_date=date.today(), status="success")
        output = self._renderer(self.repository.root, papers, effective_report, self.config)
        resolved: dict[Path, str] = {}
        for output_path, contents in output.items():
            target = (
                output_path if output_path.is_absolute() else self.repository.root / output_path
            )
            target = target.resolve()
            try:
                target.relative_to(self.repository.root.resolve())
            except ValueError as error:
                raise ValueError(
                    f"renderer returned a path outside output root: {output_path}"
                ) from error
            resolved[target] = contents
            if write and (not target.is_file() or target.read_text(encoding="utf-8") != contents):
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(contents, encoding="utf-8")
        return resolved

    def validate(self) -> None:
        """Load configuration-backed data and check generated files when available."""

        self.repository.load()
        self.repository.load_review_queue()
        expected = self.render(write=False)
        for path, contents in expected.items():
            if path.is_file() and path.read_text(encoding="utf-8") != contents:
                raise ValueError(
                    f"generated file is out of date: {path.relative_to(self.repository.root)}"
                )

    def _validate_years(self, start_year: int, end_year: int) -> None:
        if end_year < start_year:
            raise ValueError("from-year must be less than or equal to to-year")
        if start_year < self.config.start_year:
            raise ValueError(f"from-year must be at least {self.config.start_year}")
        if end_year > self.config.end_year:
            raise ValueError(f"to-year must be at most {self.config.end_year}")

    def _classify_and_deduplicate(
        self, candidates: Sequence[PaperCandidate]
    ) -> list[_ClassifiedGroup]:
        classifications = {
            id(candidate): self._classifier(candidate, self.config.keywords)
            for candidate in candidates
        }
        groups: list[_ClassifiedGroup] = []
        for group in merge_candidates(candidates, threshold=self.config.title_similarity):
            results = [classifications[id(record)] for record in group.records]
            catalogs = set().union(*(result.catalogs for result in results))
            tasks = set().union(*(result.tasks for result in results))
            modalities = set().union(*(result.modalities for result in results))
            groups.append(
                _ClassifiedGroup(
                    group=group,
                    catalogs=catalogs,
                    tasks=tasks,
                    modalities=modalities,
                )
            )
        return groups

    @staticmethod
    def _rejected_details(groups: Sequence[_ClassifiedGroup]) -> list[dict[str, str]]:
        """Record out-of-scope groups without promoting them to public data."""

        return [
            {"title": group.group.records[0].title, "reason": "out_of_scope"}
            for group in sorted(
                (group for group in groups if not group.catalogs),
                key=lambda group: normalize_title(group.group.records[0].title),
            )
        ]

    @staticmethod
    def _review_details(items: Sequence[ReviewItem]) -> list[dict[str, str]]:
        """Expose stable human review reasons in the monthly report metadata."""

        return [
            {
                "title": item.title,
                "reason": ", ".join(sorted(reason.value for reason in item.reasons)),
            }
            for item in sorted(
                items,
                key=lambda item: (
                    normalize_title(item.title),
                    ",".join(reason.value for reason in item.reasons),
                ),
            )
        ]

    def _verify(self, classified: _ClassifiedGroup, today: date) -> VerificationResult:
        return verify_group(
            classified.group,
            venues=self.config.venues,
            catalogs=classified.catalogs,
            tasks=classified.tasks,
            modalities=classified.modalities,
            today=today,
        )

    def _existing_matches(self, incoming: Paper, existing: Mapping[str, Paper]) -> list[Paper]:
        """Find existing works with Task 3's DOI/arXiv/title/fuzzy identity rules."""

        incoming_candidate = self._identity_candidate(incoming)
        return sorted(
            (
                paper
                for paper in existing.values()
                if same_work(
                    self._identity_candidate(paper),
                    incoming_candidate,
                    self.config.title_similarity,
                )
            ),
            key=lambda paper: paper.id,
        )

    @staticmethod
    def _identity_candidate(paper: Paper) -> PaperCandidate:
        """Adapt a canonical paper to Task 3's existing identity comparator."""

        return PaperCandidate(
            title=paper.title,
            authors=paper.authors,
            year=paper.year,
            venue=paper.venue,
            paper_url=paper.paper_url,
            evidence_url=paper.evidence_url,
            code_url=paper.code_url,
            project_url=paper.project_url,
            doi=paper.doi,
            arxiv_id=paper.arxiv_id,
            source="canonical",
            source_kind=SourceKind.OFFICIAL,
            claimed_status=paper.status,
        )

    @staticmethod
    def _merge_existing(previous: Paper, incoming: Paper) -> Paper:
        """Preserve prior enrichment while refreshing authoritative publication data."""

        return incoming.model_copy(
            update={
                "catalogs": previous.catalogs | incoming.catalogs,
                "tasks": previous.tasks | incoming.tasks,
                "modalities": previous.modalities | incoming.modalities,
                "code_url": incoming.code_url or previous.code_url,
                "project_url": incoming.project_url or previous.project_url,
                "doi": incoming.doi or previous.doi,
                "arxiv_id": incoming.arxiv_id or previous.arxiv_id,
                "sources": previous.sources | incoming.sources,
                "first_seen": previous.first_seen,
            }
        )

    @staticmethod
    def _combine_existing(left: Paper, right: Paper) -> Paper:
        """Coalesce pre-existing accidental duplicates under the first stable ID."""

        return left.model_copy(
            update={
                "catalogs": left.catalogs | right.catalogs,
                "tasks": left.tasks | right.tasks,
                "modalities": left.modalities | right.modalities,
                "code_url": left.code_url or right.code_url,
                "project_url": left.project_url or right.project_url,
                "doi": left.doi or right.doi,
                "arxiv_id": left.arxiv_id or right.arxiv_id,
                "sources": left.sources | right.sources,
                "first_seen": min(left.first_seen, right.first_seen),
                "last_verified": max(left.last_verified, right.last_verified),
            }
        )

    def _merge_reviews(
        self,
        existing: Sequence[ReviewItem],
        incoming: Sequence[ReviewItem],
        public_papers: Sequence[Paper],
    ) -> list[ReviewItem]:
        unresolved = [
            item
            for item in [*existing, *incoming]
            if not any(
                same_work(
                    record,
                    self._identity_candidate(paper),
                    self.config.title_similarity,
                )
                for record in item.records
                for paper in public_papers
            )
        ]
        unique = {_review_identity(item): item for item in unresolved}
        return list(unique.values())

    def _check_links(self, papers: Iterable[Paper]) -> dict[str, list[str]]:
        if self._link_checker is None:
            return {}
        failures: dict[str, list[str]] = {}
        for paper in papers:
            broken = sorted(
                {str(result.url) for result in self._link_checker(paper) if result.broken}
            )
            if broken:
                failures[paper.id] = broken
        return failures
