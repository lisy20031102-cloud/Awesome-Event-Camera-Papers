"""Opt-in bounded checks against official sources used by the initial backfill."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import sys

import pytest

from event_camera_papers.cli import build_pipeline

ROOT = Path(__file__).parents[2]
SCRIPT = ROOT / "scripts" / "backfill.py"
LIVE_SOURCES = ("cvf", "ecva", "openreview", "pmlr", "crossref", "openalex", "dblp", "arxiv")
SPEC = importlib.util.spec_from_file_location("backfill", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
backfill = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = backfill
SPEC.loader.exec_module(backfill)


@pytest.mark.integration
def test_default_official_sources_need_no_secret_and_report_candidates_or_errors() -> None:
    """Every enabled default official source is credential-free and auditable."""

    if os.environ.get("EVENT_PAPERS_LIVE_TESTS") != "1":
        pytest.skip("set EVENT_PAPERS_LIVE_TESTS=1 to run bounded network checks")

    reports = backfill.live_source_reports()
    assert tuple(report.source for report in reports) == LIVE_SOURCES
    assert all(report.year == 2024 for report in reports)
    assert all(report.candidate_count > 0 or report.error for report in reports)
    assert all("token" not in report.source.casefold() for report in reports)


def test_live_harness_has_all_eight_independent_real_adapter_names() -> None:
    """The opt-in harness covers every configured adapter without test doubles."""

    # The test stays offline: it checks construction only.  The marked test
    # above calls the same function with real CachedHttpClient instances.
    import httpx

    with httpx.Client(trust_env=False) as client:
        transport = backfill._BoundedLiveTransport(
            backfill.CachedHttpClient(client, ROOT / ".cache" / "live-test", retries=1)
        )
        assert (
            tuple(collector.name for collector in backfill._live_collectors(transport))
            == LIVE_SOURCES
        )


def test_default_collector_registry_has_independent_structured_error_paths(tmp_path: Path) -> None:
    """All default collectors can be constructed without a secret or a network run."""

    for relative in ("config", "data"):
        source = ROOT / relative
        target = tmp_path / relative
        target.mkdir(parents=True, exist_ok=True)
        for item in source.iterdir():
            if item.is_file():
                (target / item.name).write_bytes(item.read_bytes())
    pipeline = build_pipeline(tmp_path, current_year=2026)
    registry = pipeline._collectors
    expected = {"cvf", "ecva", "openreview", "pmlr", "crossref", "openalex", "dblp", "arxiv"}
    assert {collector.name for collector in registry.collectors} == expected

    for collector in registry.collectors:
        collector.collect = lambda years, name=collector.name: (_ for _ in ()).throw(  # type: ignore[attr-defined,method-assign]
            RuntimeError(f"bounded {name} source error")
        )
    results = registry.collect(range(2026, 2027))
    assert {result.source for result in results} == expected
    assert all(result.candidates or result.error for result in results)
