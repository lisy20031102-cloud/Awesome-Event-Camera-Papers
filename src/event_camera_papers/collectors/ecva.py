"""Collector for official European Conference on Computer Vision proceedings."""

from collections.abc import Mapping
import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup
from bs4.element import NavigableString, Tag

from event_camera_papers.collectors.base import CollectorParseError
from event_camera_papers.collectors.cvf import (
    TextTransport,
    _authors_from_text,
    _title_link,
    official_paper_url,
)
from event_camera_papers.models import PaperCandidate, PublicationStatus, SourceKind


ECVA_TITLE_SELECTOR = "dt.ptitle"
ECVA_TITLE_CLASS = "ptitle"
ECVA_AUTHOR_CONTAINER_TAG = "dd"
DEFAULT_ECCV_PROCEEDINGS_URLS = {2024: "https://www.ecva.net/papers.php"}
ECVA_OFFICIAL_HOSTS = frozenset({"ecva.net", "www.ecva.net"})


_YEAR_MARKER = re.compile(r"(?<!\d)(?:ECCV\s*)?(20\d{2})(?!\d)", re.IGNORECASE)


def _is_aggregate_proceedings_url(proceedings_url: str) -> bool:
    return urlsplit(proceedings_url).path.casefold().endswith("/papers.php")


def _entry_link_year(entry: Tag) -> int | None:
    link = entry.select_one("a[href]")
    if not isinstance(link, Tag):
        return None
    href = link.get("href")
    if not isinstance(href, str):
        return None
    match = _YEAR_MARKER.search(href)
    return int(match.group(1)) if match else None


def _marker_year(tag: Tag) -> int | None:
    """Return a year only for an explicit ECVA section marker element."""

    name = tag.name
    if name in {"h1", "h2", "h3", "h4", "h5", "h6", "strong", "b"}:
        evidence = " ".join(
            str(value)
            for value in (tag.get("id"), tag.get("name"), tag.get_text(" ", strip=True))
            if value
        )
        match = _YEAR_MARKER.search(evidence)
    elif name == "a" and (tag.has_attr("id") or tag.has_attr("name")):
        evidence = " ".join(str(value) for value in (tag.get("id"), tag.get("name")) if value)
        match = _YEAR_MARKER.search(evidence)
    elif name in {"div", "p", "span"}:
        direct_text = " ".join(
            child.strip()
            for child in tag.children
            if isinstance(child, NavigableString) and child.strip()
        )
        attributes = " ".join(str(value) for value in (tag.get("id"), tag.get("name")) if value)
        match = _YEAR_MARKER.search(attributes) or _YEAR_MARKER.fullmatch(direct_text)
    else:
        return None
    return int(match.group(1)) if match else None


def _year_markers(soup: BeautifulSoup) -> list[tuple[Tag, int]]:
    """Find ordered, non-nested explicit year-marker nodes."""

    markers: list[tuple[Tag, int]] = []
    for tag in soup.find_all(True):
        if not isinstance(tag, Tag):
            continue
        year = _marker_year(tag)
        if year is None:
            continue
        if any(parent is marker for parent in tag.parents for marker, _ in markers):
            continue
        markers.append((tag, year))
    return markers


def _year_entries(soup: BeautifulSoup, year: int, proceedings_url: str) -> list[Tag]:
    """Return entries from an explicitly labelled year section when present.

    ECVA's aggregate page has historically mixed multiple proceedings years.
    A caller-provided year is therefore *not* evidence that every ``dt.ptitle``
    on the page belongs to that year.  Legacy single-year fixtures/pages without
    any year headings remain supported, but a page with headings must expose the
    requested section unambiguously.
    """

    headings = _year_markers(soup)
    if not headings:
        unsectioned_entries = list(soup.select(ECVA_TITLE_SELECTOR))
        if _is_aggregate_proceedings_url(proceedings_url):
            inferred = [(entry, _entry_link_year(entry)) for entry in unsectioned_entries]
            if not unsectioned_entries or any(entry_year is None for _, entry_year in inferred):
                raise CollectorParseError(
                    "ECVA aggregate proceedings has no unambiguous year marker or per-paper year"
                )
            selected = [entry for entry, entry_year in inferred if entry_year == year]
            if not selected:
                raise CollectorParseError(
                    f"ECVA aggregate proceedings has no per-paper record for requested year {year}"
                )
            return selected
        return unsectioned_entries

    requested = [tag for tag, labelled_year in headings if labelled_year == year]
    if not requested:
        years = sorted({labelled_year for _, labelled_year in headings})
        raise CollectorParseError(
            f"ECVA proceedings has year sections {years} but no section for requested year {year}"
        )

    entries: list[Tag] = []
    for marker_index, (heading, labelled_year) in enumerate(headings):
        if labelled_year != year:
            continue
        boundary = headings[marker_index + 1][0] if marker_index + 1 < len(headings) else None
        for node in heading.find_all_next():
            if boundary is not None and node is boundary:
                break
            if (
                isinstance(node, Tag)
                and node.name == "dt"
                and ECVA_TITLE_CLASS in node.get_attribute_list("class")
            ):
                entries.append(node)
    return entries


def parse_ecva_proceedings(
    html: str, year: int, venue: str, proceedings_url: str
) -> list[PaperCandidate]:
    """Parse an official ECVA paper listing."""

    soup = BeautifulSoup(html, "html.parser")
    entries = _year_entries(soup, year, proceedings_url)
    if not entries:
        raise CollectorParseError(
            f"ECVA proceedings missing paper title selector '{ECVA_TITLE_SELECTOR}'"
        )

    candidates: list[PaperCandidate] = []
    for entry in entries:
        link = _title_link(entry, source="ECVA")
        author_container = entry.find_next_sibling(ECVA_AUTHOR_CONTAINER_TAG)
        if not isinstance(author_container, Tag):
            raise CollectorParseError("ECVA proceedings paper missing author container 'dd'")
        paper_url = official_paper_url(
            str(link["href"]),
            source="ECVA",
            proceedings_url=proceedings_url,
            official_hosts=ECVA_OFFICIAL_HOSTS,
        )
        candidates.append(
            PaperCandidate(
                title=link.get_text(" ", strip=True),
                authors=_authors_from_text(
                    author_container.get_text(" ", strip=True), source="ECVA"
                ),
                year=year,
                venue=venue,
                paper_url=paper_url,
                evidence_url=paper_url,
                source="ecva",
                source_kind=SourceKind.OFFICIAL,
                claimed_status=PublicationStatus.PUBLISHED,
            )
        )
    return candidates


class ECVACollector:
    """Collect published ECCV papers from configured official ECVA pages."""

    name = "ecva"

    def __init__(
        self,
        http: TextTransport,
        *,
        proceedings_urls: Mapping[int, str] | None = None,
    ) -> None:
        self._http = http
        self._proceedings_urls = (
            proceedings_urls if proceedings_urls is not None else DEFAULT_ECCV_PROCEEDINGS_URLS
        )

    def collect(self, years: range) -> list[PaperCandidate]:
        candidates: list[PaperCandidate] = []
        for year in years:
            proceedings_url = self._proceedings_urls.get(year)
            if proceedings_url is None:
                continue
            candidates.extend(
                parse_ecva_proceedings(
                    self._http.get_text(proceedings_url), year, "ECCV", proceedings_url
                )
            )
        return candidates
