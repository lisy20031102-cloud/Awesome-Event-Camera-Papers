"""Typer commands for deterministic local and scheduled curation runs."""

from collections.abc import Mapping
from datetime import date
import json
from pathlib import Path
import shutil
from typing import Annotated

import httpx
import typer

from event_camera_papers.collectors import Collector, CollectorRegistry
from event_camera_papers.collectors.arxiv import ArxivCollector
from event_camera_papers.collectors.crossref import CrossrefCollector
from event_camera_papers.collectors.cvf import CVFCollector
from event_camera_papers.collectors.dblp import DBLPCollector
from event_camera_papers.collectors.ecva import ECVACollector
from event_camera_papers.collectors.openalex import OpenAlexCollector
from event_camera_papers.collectors.openreview import OpenReviewCollector
from event_camera_papers.collectors.pmlr import PMLRCollector
from event_camera_papers.config import AppConfig, VenueConfig, load_config
from event_camera_papers.http import CachedHttpClient
from event_camera_papers.linkcheck import broken_links, check_links
from event_camera_papers.pipeline import UpdatePipeline
from event_camera_papers.repository import PaperRepository, SchemaValidationError
from event_camera_papers.models import UpdateReport
from event_camera_papers.reporting import resolve_report_path, write_monthly_report


app = typer.Typer(add_completion=False, no_args_is_help=True)


class _FixtureJsonTransport:
    """Offline transport supplying the checked-in OpenReview fixture."""

    def __init__(self, payload: object) -> None:
        self._payload = payload

    def get_json(self, url: str) -> object:
        return self._payload


def _venue_names(venues: VenueConfig) -> Mapping[str, str]:
    return {
        raw_name: venue.name for venue in venues.venues for raw_name in (venue.name, *venue.aliases)
    }


def _configured_queries(config: AppConfig) -> tuple[str, ...]:
    """Use versioned topic phrases and omit unsafe bare discovery acronyms."""

    seen: set[str] = set()
    queries: list[str] = []
    for value in (*config.keywords.event_camera, *config.keywords.visual_snn):
        query = " ".join(value.split())
        if not query or query.casefold() == "snn":
            continue
        if query.casefold() not in seen:
            seen.add(query.casefold())
            queries.append(query)
    return tuple(queries)


def _venues_for_collector(config: AppConfig, collector: str) -> VenueConfig:
    return VenueConfig(
        venues=tuple(
            venue for venue in config.venues.venues if collector in venue.enabled_collectors
        )
    )


def _load_fixture_collectors(root: Path) -> CollectorRegistry:
    fixture = root / "tests" / "fixtures" / "openreview_iclr_2026.json"
    payload = json.loads(fixture.read_text(encoding="utf-8"))
    collector = OpenReviewCollector(
        _FixtureJsonTransport(payload),
        venue_ids={"ICLR": {2026: "ICLR.cc/2026/Conference"}},
    )
    return CollectorRegistry([collector])


def _clear_cache(cache_dir: Path) -> None:
    """Remove only the explicitly requested project-local HTTP cache."""

    if cache_dir.exists():
        shutil.rmtree(cache_dir)


def _project_cache_path(output_root: Path, configured_path: Path) -> Path:
    """Resolve a cache path only when it remains inside the output root."""

    if configured_path.is_absolute():
        raise ValueError("cache_dir must be a relative project-local path")
    if ".." in configured_path.parts:
        raise ValueError("cache_dir must not contain '..'")
    candidate = (output_root / configured_path).resolve()
    if candidate == output_root:
        raise ValueError("cache_dir must be a subdirectory of output_root")
    try:
        candidate.relative_to(output_root)
    except ValueError as error:
        raise ValueError("cache_dir resolves outside output_root") from error
    return candidate


def build_pipeline(
    root: Path | str,
    *,
    offline: bool = False,
    refresh_cache: bool = False,
    with_collectors: bool = True,
    current_year: int | None = None,
) -> UpdatePipeline:
    """Create the production or offline-fixture pipeline rooted at ``root``."""

    output_root = Path(root).resolve()
    year = date.today().year if current_year is None else current_year
    config = load_config(output_root / "config", current_year=year)
    repository = PaperRepository(
        output_root,
        venues=config.venues,
        schema_path=output_root / "data" / "schema.json",
    )
    cache_dir = _project_cache_path(output_root, config.cache_dir)
    if not with_collectors:
        return UpdatePipeline(config=config, repository=repository, link_checker=None)
    if offline:
        return UpdatePipeline(
            config=config,
            repository=repository,
            collector_registry=_load_fixture_collectors(output_root),
            link_checker=None,
        )

    if refresh_cache:
        _clear_cache(cache_dir)
    transport = CachedHttpClient(
        httpx.Client(trust_env=False),
        cache_dir,
        timeout_seconds=config.timeout_seconds,
        retries=config.retries,
    )
    enabled = {name for venue in config.venues.venues for name in venue.enabled_collectors}
    queries = _configured_queries(config)
    collectors: list[Collector] = []
    if "openreview" in enabled:
        from event_camera_papers.collectors.openreview import DEFAULT_VENUE_IDS

        venue_ids = {
            venue.name: DEFAULT_VENUE_IDS[venue.name]
            for venue in _venues_for_collector(config, "openreview").venues
            if venue.name in DEFAULT_VENUE_IDS
        }
        collectors.append(OpenReviewCollector(transport, venue_ids=venue_ids))
    if "cvf" in enabled:
        collectors.append(
            CVFCollector(
                transport,
                venues=tuple(venue.name for venue in _venues_for_collector(config, "cvf").venues),
            )
        )
    if "pmlr" in enabled:
        collectors.append(PMLRCollector(transport))
    if "ecva" in enabled:
        collectors.append(ECVACollector(transport))
    if "crossref" in enabled:
        collectors.append(
            CrossrefCollector(
                transport,
                allowed_containers=_venue_names(_venues_for_collector(config, "crossref")),
                queries=queries,
            )
        )
    if "openalex" in enabled:
        collectors.append(
            OpenAlexCollector(
                transport,
                allowed_containers=_venue_names(_venues_for_collector(config, "openalex")),
                queries=queries,
            )
        )
    if "dblp" in enabled:
        collectors.append(
            DBLPCollector(
                transport,
                allowed_venues=_venue_names(_venues_for_collector(config, "dblp")),
                queries=queries,
            )
        )
    if "arxiv" in config.discovery_collectors:
        collectors.append(ArxivCollector(transport, queries=queries))
    registry = CollectorRegistry(collectors)
    return UpdatePipeline(config=config, repository=repository, collector_registry=registry)


def _invalid_input(error: Exception) -> None:
    typer.echo(f"Invalid input/data: {error}")
    raise typer.Exit(code=2)


@app.command()
def update(
    from_year: Annotated[int, typer.Option("--from-year", min=2024)] = 2024,
    to_year: Annotated[int | None, typer.Option("--to-year")] = None,
    offline: Annotated[
        bool, typer.Option("--offline", help="Use checked-in source fixtures.")
    ] = False,
    refresh_cache: Annotated[
        bool,
        typer.Option("--refresh-cache", help="Discard the project HTTP cache before collection."),
    ] = False,
    output_root: Annotated[Path, typer.Option("--output-root")] = Path("."),
    report_path: Annotated[
        Path | None,
        typer.Option("--report-path", help="Project-local Markdown monthly report path."),
    ] = None,
    run_date: Annotated[
        str | None,
        typer.Option("--run-date", help="ISO date used for deterministic scheduled reports."),
    ] = None,
) -> None:
    """Collect papers for an explicit year range and update canonical YAML."""

    if to_year is not None and from_year > to_year:
        _invalid_input(ValueError("from-year must be less than or equal to to-year"))
    try:
        root = output_root.resolve()
        effective_date = date.today() if run_date is None else date.fromisoformat(run_date)
        # Validate the user-controlled destination before collection can change
        # canonical YAML, so an escaping report path is never a partial update.
        resolve_report_path(
            root, report_path, UpdateReport(run_date=effective_date, status="success")
        )
        pipeline = build_pipeline(root, offline=offline, refresh_cache=refresh_cache)
        end_year = pipeline.config.end_year if to_year is None else to_year
        report = pipeline.run(from_year, end_year, effective_date)
        written_report = write_monthly_report(root, report_path, report)
    except (OSError, ValueError, SchemaValidationError, json.JSONDecodeError) as error:
        _invalid_input(error)

    mode = "offline fixture collectors" if offline else "network collectors"
    typer.echo(
        f"Update completed with {mode}: added={len(report.added_ids)} "
        f"updated={len(report.updated_ids)} duplicates={report.duplicate_count} "
        f"review={report.review_count} source-errors={report.metadata['source_error_count']} "
        f"broken-links={sum(len(urls) for urls in report.broken_links.values())}"
    )
    typer.echo(f"Monthly report: {written_report.relative_to(root)}")
    if report.status == "partial":
        raise typer.Exit(code=1)


@app.command()
def render(
    output_root: Annotated[Path, typer.Option("--output-root")] = Path("."),
) -> None:
    """Regenerate documentation from canonical YAML without network access."""

    try:
        pipeline = build_pipeline(output_root, with_collectors=False)
        generated = pipeline.render()
    except (OSError, ValueError, SchemaValidationError, json.JSONDecodeError) as error:
        _invalid_input(error)
    typer.echo(f"Rendered {len(generated)} generated file(s).")


@app.command()
def validate(
    output_root: Annotated[Path, typer.Option("--output-root")] = Path("."),
) -> None:
    """Validate configuration, schema-backed YAML, and available generated files."""

    try:
        pipeline = build_pipeline(output_root, with_collectors=False)
        pipeline.validate()
    except (OSError, ValueError, SchemaValidationError, json.JSONDecodeError) as error:
        _invalid_input(error)
    typer.echo("Configuration, canonical data, and generated files are valid.")


@app.command(name="link-check")
def link_check(
    output_root: Annotated[Path, typer.Option("--output-root")] = Path("."),
) -> None:
    """Check canonical URLs without writing paper data or generated files."""

    try:
        root = output_root.resolve()
        config = load_config(root / "config", current_year=date.today().year)
        repository = PaperRepository(
            root,
            venues=config.venues,
            schema_path=root / "data" / "schema.json",
        )
        reports = [report for paper in repository.load() for report in check_links(paper)]
    except (OSError, ValueError, SchemaValidationError, json.JSONDecodeError) as error:
        _invalid_input(error)

    failures = broken_links(reports)
    typer.echo(f"Checked {len(reports)} link(s); broken={len(failures)}.")
    if failures:
        for report in failures:
            typer.echo(f"{report.kind}: {report.url} ({report.error or report.status_code})")
        raise typer.Exit(code=1)
