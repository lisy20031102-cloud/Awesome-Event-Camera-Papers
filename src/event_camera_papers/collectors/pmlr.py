"""Collector for official Proceedings of Machine Learning Research pages."""

from collections.abc import Mapping

from bs4 import BeautifulSoup
from bs4.element import Tag

from event_camera_papers.collectors.base import CollectorParseError
from event_camera_papers.collectors.cvf import TextTransport, _authors_from_text, official_paper_url
from event_camera_papers.models import PaperCandidate, PublicationStatus, SourceKind


PMLR_PROCEEDINGS_URL = "https://proceedings.mlr.press/v{volume}/"
PMLR_PAPER_SELECTOR = "div.paper"
PMLR_TITLE_SELECTOR = "p.title a[href]"
PMLR_AUTHORS_SELECTOR = ".authors"
DEFAULT_ICML_VOLUMES = {2024: 235, 2025: 267}
PMLR_OFFICIAL_HOSTS = frozenset({"proceedings.mlr.press"})


def parse_pmlr_proceedings(
    html: str, year: int, venue: str, proceedings_url: str
) -> list[PaperCandidate]:
    """Parse one PMLR volume's paper cards."""

    soup = BeautifulSoup(html, "html.parser")
    entries = soup.select(PMLR_PAPER_SELECTOR)
    if not entries:
        raise CollectorParseError(
            f"PMLR proceedings missing paper selector '{PMLR_PAPER_SELECTOR}'"
        )

    candidates: list[PaperCandidate] = []
    for entry in entries:
        title_link = entry.select_one(PMLR_TITLE_SELECTOR)
        if not isinstance(title_link, Tag) or not title_link.get("href"):
            raise CollectorParseError(
                f"PMLR proceedings paper missing title link selector '{PMLR_TITLE_SELECTOR}'"
            )
        title = title_link.get_text(" ", strip=True)
        if not title:
            raise CollectorParseError("PMLR proceedings paper missing title text")
        authors = entry.select_one(PMLR_AUTHORS_SELECTOR)
        if not isinstance(authors, Tag):
            raise CollectorParseError(
                f"PMLR proceedings paper missing authors selector '{PMLR_AUTHORS_SELECTOR}'"
            )
        paper_url = official_paper_url(
            str(title_link["href"]),
            source="PMLR",
            proceedings_url=proceedings_url,
            official_hosts=PMLR_OFFICIAL_HOSTS,
        )
        candidates.append(
            PaperCandidate(
                title=title,
                authors=_authors_from_text(authors.get_text(" ", strip=True), source="PMLR"),
                year=year,
                venue=venue,
                paper_url=paper_url,
                evidence_url=paper_url,
                source="pmlr",
                source_kind=SourceKind.OFFICIAL,
                claimed_status=PublicationStatus.PUBLISHED,
            )
        )
    return candidates


class PMLRCollector:
    """Collect ICML papers from configured official PMLR volume IDs."""

    name = "pmlr"

    def __init__(
        self,
        http: TextTransport,
        *,
        icml_volumes: Mapping[int, int] | None = None,
    ) -> None:
        self._http = http
        self._icml_volumes = icml_volumes if icml_volumes is not None else DEFAULT_ICML_VOLUMES

    def collect(self, years: range) -> list[PaperCandidate]:
        candidates: list[PaperCandidate] = []
        for year in years:
            volume = self._icml_volumes.get(year)
            if volume is None:
                continue
            proceedings_url = PMLR_PROCEEDINGS_URL.format(volume=volume)
            candidates.extend(
                parse_pmlr_proceedings(
                    self._http.get_text(proceedings_url), year, "ICML", proceedings_url
                )
            )
        return candidates
