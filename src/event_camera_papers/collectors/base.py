"""Collector interfaces and isolated source execution."""

from collections.abc import Iterable
from typing import Protocol

from event_camera_papers.models import PaperCandidate, SourceResult


class CollectorParseError(ValueError):
    """A source response cannot be decoded into complete paper candidates."""


class Collector(Protocol):
    """A source adapter that produces candidate papers for a range of years."""

    name: str

    def collect(self, years: range) -> list[PaperCandidate]: ...


class CollectorRegistry:
    """Run collectors independently so one failed source cannot stop collection."""

    def __init__(self, collectors: Iterable[Collector]) -> None:
        self.collectors = tuple(collectors)

    def collect(self, years: range) -> list[SourceResult]:
        """Collect from every source, preserving any individual source error."""

        results: list[SourceResult] = []
        for collector in self.collectors:
            try:
                candidates = collector.collect(years)
            except Exception as error:
                results.append(SourceResult(source=collector.name, error=str(error)))
            else:
                results.append(SourceResult(source=collector.name, candidates=candidates))
        return results
