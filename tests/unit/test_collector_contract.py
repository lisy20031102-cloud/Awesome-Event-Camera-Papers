from event_camera_papers.collectors import CollectorRegistry
from event_camera_papers.models import PaperCandidate, SourceResult


class FailingCollector:
    name = "failing-source"

    def collect(self, years: range) -> list[PaperCandidate]:
        raise RuntimeError("upstream unavailable")


def test_registry_returns_source_error_when_collector_fails() -> None:
    registry = CollectorRegistry([FailingCollector()])

    results = registry.collect(range(2024, 2026))

    assert results == [
        SourceResult(source="failing-source", error="upstream unavailable"),
    ]
