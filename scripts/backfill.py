#!/usr/bin/env python3
"""Create the reviewed, official-proceedings initial paper catalog.

The checked-in bounded seed is deliberately small and auditable rather than a
scraped dump. Every row names an official CVF Open Access page which is both
the public paper link and the publication evidence. ``--verify-live`` calls
every configured source adapter with a bounded real request; normal ``--write``
is reproducible offline from the reviewed provenance manifest.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import argparse
from pathlib import Path
import re
import os
import sys
from tempfile import TemporaryDirectory
from urllib.request import Request, urlopen

import httpx
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from event_camera_papers.collectors import Collector  # noqa: E402
from event_camera_papers.collectors.arxiv import ArxivCollector  # noqa: E402
from event_camera_papers.collectors.crossref import CrossrefCollector  # noqa: E402
from event_camera_papers.collectors.cvf import CVFCollector, parse_cvf_proceedings  # noqa: E402
from event_camera_papers.collectors.dblp import DBLPCollector  # noqa: E402
from event_camera_papers.collectors.ecva import ECVACollector  # noqa: E402
from event_camera_papers.collectors.openalex import OpenAlexCollector  # noqa: E402
from event_camera_papers.collectors.openreview import OpenReviewCollector  # noqa: E402
from event_camera_papers.collectors.pmlr import PMLRCollector  # noqa: E402
from event_camera_papers.config import load_config  # noqa: E402
from event_camera_papers.http import CachedHttpClient  # noqa: E402
from event_camera_papers.models import Catalog, Paper, PublicationStatus  # noqa: E402
from event_camera_papers.normalization import normalize_title, paper_id  # noqa: E402
from event_camera_papers.pipeline import UpdatePipeline  # noqa: E402
from event_camera_papers.repository import PaperRepository  # noqa: E402


VERIFIED_ON = date(2026, 7, 17)
CVF = "https://openaccess.thecvf.com"
CVF_LISTINGS = {year: f"{CVF}/CVPR{year}?day=all" for year in (2024, 2025, 2026)}
AUDIT_MANIFEST = ROOT / "data" / "backfill" / "cvf-audit.yml"


@dataclass(frozen=True)
class Seed:
    """One manually reviewed official-proceedings record."""

    title: str
    authors: tuple[str, ...]
    year: int
    catalogs: frozenset[Catalog]
    tasks: frozenset[str]
    url: str


EVENT = Catalog.EVENT_CAMERA
SNN = Catalog.VISUAL_SNN


# Review notes: all titles, authors, years, and proceedings links were checked
# against the CVF listing pages on 2026-07-17.  CVF lists these as published
# CVPR proceedings papers, so no venue claim is inferred from arXiv metadata.
def _manifest_string_list(value: object, *, field: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(
        isinstance(item, str) and item.strip() for item in value
    ):
        raise ValueError(f"CVF audit manifest field '{field}' must be a non-empty string list")
    return tuple(item.strip() for item in value)


def load_audited_seed_manifest(path: Path = AUDIT_MANIFEST) -> tuple[Seed, ...]:
    """Load the reviewed bounded bootstrap decisions from their single source of truth."""

    with path.open(encoding="utf-8") as handle:
        manifest = yaml.safe_load(handle)
    if not isinstance(manifest, dict):
        raise ValueError("CVF audit manifest must be a mapping")
    if manifest.get("schema_version") != 1 or manifest.get("coverage") != "bounded_seed":
        raise ValueError(
            "CVF audit manifest must declare schema_version=1 and coverage=bounded_seed"
        )
    entries = manifest.get("entries")
    if not isinstance(entries, list) or not entries:
        raise ValueError("CVF audit manifest must contain at least one entry")

    seeds: list[Seed] = []
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("include") is not True:
            continue
        title = entry.get("title")
        year = entry.get("year")
        url = entry.get("official_url")
        if not isinstance(title, str) or not title.strip() or not isinstance(year, int):
            raise ValueError(
                "included CVF audit entry must have a non-empty title and integer year"
            )
        if not isinstance(url, str) or not url.startswith(f"{CVF}/content/CVPR{year}/html/"):
            raise ValueError("included CVF audit entry must have a CVF CVPR official URL")
        catalogs = _manifest_string_list(entry.get("catalogs"), field="catalogs")
        try:
            typed_catalogs = frozenset(Catalog(catalog) for catalog in catalogs)
        except ValueError as error:
            raise ValueError("included CVF audit entry has an unknown catalog") from error
        if not typed_catalogs:
            raise ValueError("included CVF audit entry must have at least one catalog")
        seeds.append(
            Seed(
                title=title.strip(),
                authors=_manifest_string_list(entry.get("authors"), field="authors"),
                year=year,
                catalogs=typed_catalogs,
                tasks=frozenset(_manifest_string_list(entry.get("tasks"), field="tasks")),
                url=url,
            )
        )
    if not seeds:
        raise ValueError("CVF audit manifest has no included entries")
    return tuple(seeds)


# This is deliberately loaded from data/backfill/cvf-audit.yml, not maintained
# as a second Python copy.  The manifest records the reviewed inclusion decision
# and the precise official CVF URL for every bounded bootstrap record.
FALLBACK_SEEDS = load_audited_seed_manifest()


# A compact, deterministic audit manifest.  The three official listing URLs
# provide title/authors/URL/year; these rules provide the review decision.  A
# record is included only when its title explicitly identifies event-camera
# input or a visual-conference spiking model.  Generic "event" work (events in
# language/video generation, event spotting, etc.) is excluded with the reason
# below rather than silently disappearing.
EVENT_CAMERA_PATTERN = re.compile(
    r"event[- ](?:based|camera|cameras|stream|streams|frame|frames|image|images|rgb|dvs|"
    r"driven|illumination|edge|raw|derived|augmented)|\bfrom events?\b|\bwith events?\b",
    re.IGNORECASE,
)
VISUAL_SNN_PATTERN = re.compile(
    r"\bspiking (?:neural|transformer|temporal)|\bspiking neurons",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class AuditDecision:
    """One fully traceable candidate decision from an official listing."""

    title: str
    authors: tuple[str, ...]
    year: int
    url: str
    include: bool
    catalogs: frozenset[Catalog]
    reason: str


def audit_cvf_html(html: str, year: int) -> list[AuditDecision]:
    """Derive every lexical candidate decision from one official CVF listing."""

    records = parse_cvf_proceedings(html, year, "CVPR", CVF_LISTINGS[year])
    decisions: list[AuditDecision] = []
    for record in records:
        is_event = bool(EVENT_CAMERA_PATTERN.search(record.title))
        is_snn = bool(VISUAL_SNN_PATTERN.search(record.title))
        catalogs = frozenset(
            catalog for catalog, matches in ((EVENT, is_event), (SNN, is_snn)) if matches
        )
        # Keep all lexical candidates in the audit output; explicit negative
        # rows make generic-event exclusions reviewable rather than implicit.
        lexical = "event" in record.title.casefold() or "spiking" in record.title.casefold()
        if not lexical:
            continue
        decisions.append(
            AuditDecision(
                title=record.title,
                authors=tuple(record.authors),
                year=year,
                url=str(record.paper_url),
                include=bool(catalogs),
                catalogs=catalogs,
                reason="included: explicit event-camera or visual-SNN title signal"
                if catalogs
                else "excluded: generic event or non-visual spiking title lacks a scope signal",
            )
        )
    return decisions


def collect_audited_cvf_seeds(
    timeout_seconds: float = 30.0,
) -> tuple[list[Seed], list[AuditDecision]]:
    """Fetch bounded official listings and derive all reviewed include rows."""

    decisions: list[AuditDecision] = []
    for year, listing in CVF_LISTINGS.items():
        request = Request(listing, headers={"User-Agent": "Awesome-Event-Camera-Papers/0.1"})
        with urlopen(request, timeout=timeout_seconds) as response:  # noqa: S310
            decisions.extend(
                audit_cvf_html(response.read().decode("utf-8", errors="replace"), year)
            )
    seeds = [
        Seed(
            title=decision.title,
            authors=decision.authors,
            year=decision.year,
            catalogs=decision.catalogs,
            tasks=frozenset(),
            url=decision.url,
        )
        for decision in decisions
        if decision.include
    ]
    return seeds, decisions


def audited_seeds() -> tuple[list[Seed], list[AuditDecision]]:
    """Optionally refresh from official CVF listings; otherwise use the bounded manifest."""

    if os.environ.get("EVENT_PAPERS_REFRESH_CVF") != "1":
        return list(FALLBACK_SEEDS), []
    try:
        return collect_audited_cvf_seeds()
    except (OSError, TimeoutError, ValueError) as error:
        raise RuntimeError(f"CVF refresh failed: {type(error).__name__}: {error}") from error


@dataclass(frozen=True)
class LiveSourceReport:
    """One bounded official-source check suitable for opt-in integration tests."""

    source: str
    year: int
    candidate_count: int
    error: str | None = None


class _BoundedLiveTransport:
    """Use a real cached HTTP client while enforcing a tiny per-source request budget."""

    def __init__(self, http: CachedHttpClient, *, request_limit: int = 1) -> None:
        self._http = http
        self._request_limit = request_limit
        self._requests = 0

    def _claim_request(self) -> None:
        if self._requests >= self._request_limit:
            raise RuntimeError(
                f"live request budget exhausted after {self._request_limit} real request(s)"
            )
        self._requests += 1

    def get_text(self, url: str) -> str:
        self._claim_request()
        return self._http.get_text(url)

    def get_json(self, url: str) -> object:
        self._claim_request()
        return self._http.get_json(url)


def papers_from_seeds(seeds: tuple[Seed, ...] | list[Seed] = FALLBACK_SEEDS) -> list[Paper]:
    """Materialize deterministic canonical public records from reviewed seeds."""

    return [
        Paper(
            id=paper_id("CVPR", seed.year, seed.title),
            title=seed.title,
            authors=list(seed.authors),
            year=seed.year,
            venue="CVPR",
            status=PublicationStatus.PUBLISHED,
            catalogs=set(seed.catalogs),
            tasks=set(seed.tasks),
            modalities={"event camera"} if EVENT in seed.catalogs else {"visual"},
            paper_url=seed.url,
            evidence_url=seed.url,
            sources={"cvf"},
            first_seen=VERIFIED_ON,
            last_verified=VERIFIED_ON,
        )
        for seed in seeds
    ]


def _live_collectors(http: _BoundedLiveTransport) -> tuple[Collector, ...]:
    """Build all adapters with one year and one deliberately small real request each."""

    cvpr = {
        "Proceedings of the IEEE/CVF Conference on Computer Vision and Pattern Recognition": "CVPR"
    }
    return (
        CVFCollector(http, proceedings_urls={("CVPR", 2024): CVF_LISTINGS[2024]}, venues=("CVPR",)),
        ECVACollector(http, proceedings_urls={2024: "https://www.ecva.net/papers.php"}),
        OpenReviewCollector(
            http,
            venue_ids={"ICLR": {2024: "ICLR.cc/2024/Conference"}},
            page_size=1000,
        ),
        PMLRCollector(http, icml_volumes={2024: 235}),
        CrossrefCollector(
            http,
            allowed_containers=cvpr,
            queries=("event camera",),
            page_size=1,
        ),
        OpenAlexCollector(
            http,
            allowed_containers=cvpr,
            queries=("event camera",),
            page_size=1,
        ),
        DBLPCollector(
            http,
            allowed_venues={"CVPR": "CVPR"},
            queries=("event camera",),
            page_size=1,
        ),
        ArxivCollector(http, queries=("event camera",), page_size=1),
    )


def live_source_reports(timeout_seconds: float = 3.0) -> list[LiveSourceReport]:
    """Run all eight adapters independently with real, credential-free bounded requests.

    The request budget deliberately turns a collector asking for a second page
    into a structured result.  This proves the production adapter is called
    while keeping the opt-in integration test safe to run from a developer
    laptop or CI; it is not a completeness crawl.
    """

    reports: list[LiveSourceReport] = []
    with TemporaryDirectory(prefix="event-papers-live-") as cache_root:
        for expected_name in (
            "cvf",
            "ecva",
            "openreview",
            "pmlr",
            "crossref",
            "openalex",
            "dblp",
            "arxiv",
        ):
            with httpx.Client(trust_env=False) as client:
                transport = _BoundedLiveTransport(
                    CachedHttpClient(
                        client,
                        Path(cache_root) / expected_name,
                        timeout_seconds=timeout_seconds,
                        retries=1,
                    )
                )
                collector = next(
                    candidate
                    for candidate in _live_collectors(transport)
                    if candidate.name == expected_name
                )
                try:
                    candidate_count = len(collector.collect(range(2024, 2025)))
                except Exception as error:  # source isolation is the assertion under test
                    reports.append(
                        LiveSourceReport(
                            source=expected_name,
                            year=2024,
                            candidate_count=0,
                            error=f"{type(error).__name__}: {error}",
                        )
                    )
                else:
                    reports.append(
                        LiveSourceReport(
                            source=expected_name,
                            year=2024,
                            candidate_count=candidate_count,
                            error=None
                            if candidate_count
                            else "source returned no matching candidates",
                        )
                    )
    return reports


def _same_identity(left: Paper, right: Paper) -> bool:
    """Use stable identifiers before falling back to the canonical title key."""

    if left.doi and right.doi and left.doi.casefold() == right.doi.casefold():
        return True
    if left.arxiv_id and right.arxiv_id and left.arxiv_id.casefold() == right.arxiv_id.casefold():
        return True
    return normalize_title(left.title) == normalize_title(right.title)


def _merge_seed(existing: Paper, seed: Paper) -> Paper:
    """Refresh official evidence without discarding local enrichment or stable IDs."""

    return seed.model_copy(
        update={
            "id": existing.id,
            "catalogs": existing.catalogs | seed.catalogs,
            "tasks": existing.tasks | seed.tasks,
            "modalities": existing.modalities | seed.modalities,
            "code_url": existing.code_url or seed.code_url,
            "project_url": existing.project_url or seed.project_url,
            "doi": existing.doi or seed.doi,
            "arxiv_id": existing.arxiv_id or seed.arxiv_id,
            "sources": existing.sources | seed.sources,
            "first_seen": min(existing.first_seen, seed.first_seen),
            "last_verified": max(existing.last_verified, seed.last_verified),
        }
    )


def write_catalog(root: Path = ROOT) -> list[Paper]:
    """Safely merge reviewed seeds, preserving local papers and review items.

    This is intentionally additive: a bootstrap rerun must never delete a
    custom paper or an unresolved review item. Use repository maintenance tools
    for an explicit replacement; this script has no destructive mode.
    """

    config = load_config(root / "config", current_year=2026)
    repository = PaperRepository(
        root, venues=config.venues, schema_path=root / "data" / "schema.json"
    )
    existing = repository.load()
    reviews = repository.load_review_queue()
    merged = list(existing)
    seeds, _ = audited_seeds()
    for seed in papers_from_seeds(seeds):
        matches = [index for index, paper in enumerate(merged) if _same_identity(paper, seed)]
        if not matches:
            merged.append(seed)
            continue
        first = matches[0]
        merged[first] = _merge_seed(merged[first], seed)
    repository.save_all(merged, reviews)
    UpdatePipeline(config=config, repository=repository, link_checker=None).render()
    return repository.load()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--write", action="store_true", help="write canonical YAML and README artifacts"
    )
    parser.add_argument(
        "--verify-live", action="store_true", help="perform bounded official-source checks"
    )
    args = parser.parse_args()

    if args.write:
        print(f"wrote {len(write_catalog())} reviewed CVF proceedings records")
    if args.verify_live:
        for report in live_source_reports():
            print(
                f"{report.source} {report.year}: candidates={report.candidate_count} error={report.error}"
            )
        return 0
    if not args.write:
        parser.error("at least one of --write or --verify-live is required")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
