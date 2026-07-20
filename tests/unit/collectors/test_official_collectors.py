import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from event_camera_papers.collectors import CollectorRegistry
from event_camera_papers.collectors.base import CollectorParseError
from event_camera_papers.collectors.cvf import (
    CVFCollector,
    CVF_SUPPORTED_VENUES,
    DEFAULT_CVF_PROCEEDINGS_URLS,
    parse_cvf_proceedings,
)
from event_camera_papers.collectors.ecva import ECVACollector, parse_ecva_proceedings
from event_camera_papers.collectors.openreview import (
    OpenReviewCollector,
    decode_openreview_v1,
    decode_openreview_v2,
)
from event_camera_papers.collectors.pmlr import PMLRCollector, parse_pmlr_proceedings
from event_camera_papers.models import PublicationStatus, SourceKind


FIXTURES = Path(__file__).parents[2] / "fixtures"


class FixtureHttpClient:
    def __init__(self, json_payload: object | None = None, text_payload: str | None = None) -> None:
        self.json_payload = json_payload
        self.text_payload = text_payload

    def get_json(self, url: str) -> object:
        assert url.startswith("https://api2.openreview.net/")
        assert self.json_payload is not None
        return self.json_payload

    def get_text(self, url: str) -> str:
        assert url.startswith("https://")
        assert self.text_payload is not None
        return self.text_payload


class PaginatedFixtureHttpClient:
    def __init__(self, pages: dict[int, object]) -> None:
        self.pages = pages
        self.offsets: list[int] = []

    def get_json(self, url: str) -> object:
        query = parse_qs(urlsplit(url).query)
        offset = int(query["offset"][0])
        self.offsets.append(offset)
        return self.pages[offset]


class RecordingTextHttpClient:
    def __init__(self, text_payload: str) -> None:
        self.text_payload = text_payload
        self.urls: list[str] = []

    def get_text(self, url: str) -> str:
        self.urls.append(url)
        return self.text_payload


def openreview_v2_note(note_id: str, title: str) -> dict[str, object]:
    return {
        "id": note_id,
        "content": {
            "title": {"value": title},
            "authors": {"value": ["Ada Lovelace"]},
            "decision": {"value": "Accept"},
            "venueid": {"value": "ICLR.cc/2026/Conference"},
        },
    }


def test_openreview_v2_acceptance_parser_uses_official_evidence() -> None:
    payload = json.loads((FIXTURES / "openreview_iclr_2026.json").read_text(encoding="utf-8"))
    collector = OpenReviewCollector(
        FixtureHttpClient(json_payload=payload),
        venue_ids={"ICLR": {2026: "ICLR.cc/2026/Conference"}},
    )

    papers = collector.collect(range(2026, 2027))

    assert [paper.title for paper in papers] == [
        "Event-Driven Spiking Vision",
        "Language Models for Legal Text",
    ]
    paper = papers[0]
    assert paper.authors == ["Ada Lovelace", "Grace Hopper"]
    assert paper.year == 2026
    assert paper.venue == "ICLR"
    assert str(paper.paper_url) == "https://openreview.net/forum?id=event-iclr-2026"
    assert paper.evidence_url == paper.paper_url
    assert paper.source_kind == SourceKind.OFFICIAL
    assert paper.claimed_status == PublicationStatus.ACCEPTED


def test_openreview_v1_decoding_is_an_explicit_fallback() -> None:
    v1_payload = {
        "notes": [
            {
                "id": "legacy-event",
                "content": {
                    "title": "Legacy Event Vision",
                    "authors": ["Ada Lovelace"],
                    "decision": "Accept",
                    "venueid": "ICLR.cc/2026/Conference",
                },
            }
        ]
    }

    with pytest.raises(CollectorParseError, match="v2"):
        decode_openreview_v2(v1_payload)
    notes = decode_openreview_v1(v1_payload)
    collector = OpenReviewCollector(
        FixtureHttpClient(json_payload=v1_payload),
        venue_ids={"ICLR": {2026: "ICLR.cc/2026/Conference"}},
    )

    assert notes[0].title == "Legacy Event Vision"
    assert [paper.title for paper in collector.collect(range(2026, 2027))] == [
        "Legacy Event Vision"
    ]


def test_openreview_fetches_all_offset_pages_until_an_incomplete_page() -> None:
    http = PaginatedFixtureHttpClient(
        {
            0: {"notes": [openreview_v2_note("first", "First Event Vision")]},
            1: {"notes": [openreview_v2_note("second", "Second Event Vision")]},
            2: {"notes": []},
        }
    )
    collector = OpenReviewCollector(
        http,
        venue_ids={"ICLR": {2026: "ICLR.cc/2026/Conference"}},
        page_size=1,
    )

    papers = collector.collect(range(2026, 2027))

    assert [paper.title for paper in papers] == ["First Event Vision", "Second Event Vision"]
    assert http.offsets == [0, 1, 2]


def test_openreview_malformed_payload_raises_a_descriptive_parse_error() -> None:
    collector = OpenReviewCollector(
        FixtureHttpClient(json_payload={"notes": "not a list"}),
        venue_ids={"ICLR": {2026: "ICLR.cc/2026/Conference"}},
    )

    with pytest.raises(CollectorParseError, match="v2 decoding"):
        collector.collect(range(2026, 2027))


def test_openreview_omits_notes_without_an_official_acceptance_claim() -> None:
    rejected_payload = {
        "notes": [
            {
                "id": "rejected-submission",
                "content": {
                    "title": {"value": "Rejected Event Vision"},
                    "authors": {"value": ["Ada Lovelace"]},
                    "decision": {"value": "Reject"},
                    "venueid": {"value": "ICLR.cc/2026/Conference/Submission"},
                },
            }
        ]
    }
    collector = OpenReviewCollector(
        FixtureHttpClient(json_payload=rejected_payload),
        venue_ids={"ICLR": {2026: "ICLR.cc/2026/Conference"}},
    )

    assert collector.collect(range(2026, 2027)) == []


@pytest.mark.parametrize(
    ("collector_type", "fixture_name", "year", "venue", "title", "parser"),
    [
        (
            CVFCollector,
            "cvf_cvpr_2025.html",
            2025,
            "CVPR",
            "Event Vision for Object Detection",
            parse_cvf_proceedings,
        ),
        (
            PMLRCollector,
            "pmlr_icml_2025.html",
            2025,
            "ICML",
            "Visual Spiking Networks for Event Streams",
            parse_pmlr_proceedings,
        ),
        (
            ECVACollector,
            "ecva_eccv_2024.html",
            2024,
            "ECCV",
            "Event Cameras for Dense Depth",
            parse_ecva_proceedings,
        ),
    ],
)
def test_official_html_collectors_preserve_metadata_and_relative_urls(
    collector_type: type[CVFCollector] | type[PMLRCollector] | type[ECVACollector],
    fixture_name: str,
    year: int,
    venue: str,
    title: str,
    parser: object,
) -> None:
    html = (FIXTURES / fixture_name).read_text(encoding="utf-8")
    if collector_type is CVFCollector:
        collector = collector_type(FixtureHttpClient(text_payload=html), venues=(venue,))
    else:
        collector = collector_type(FixtureHttpClient(text_payload=html))

    papers = collector.collect(range(year, year + 1))

    assert len(papers) == 2
    paper = next(item for item in papers if item.title == title)
    assert paper.authors == ["Ada Lovelace", "Grace Hopper"]
    assert paper.year == year
    assert paper.venue == venue
    assert str(paper.paper_url).startswith("https://")
    assert paper.evidence_url == paper.paper_url
    assert paper.source_kind == SourceKind.OFFICIAL
    assert paper.claimed_status == PublicationStatus.PUBLISHED

    with pytest.raises(CollectorParseError, match="missing"):
        parser("<html><body>empty</body></html>", year, venue, "https://example.org/proceedings")  # type: ignore[operator]


def test_cvf_default_mapping_skips_invalid_venue_year_pairs() -> None:
    html = (FIXTURES / "cvf_cvpr_2025.html").read_text(encoding="utf-8")
    http = RecordingTextHttpClient(html)
    collector = CVFCollector(http)

    collector.collect(range(2024, 2027))

    assert http.urls == [
        DEFAULT_CVF_PROCEEDINGS_URLS[(venue, year)]
        for venue in CVF_SUPPORTED_VENUES
        for year in range(2024, 2027)
        if (venue, year) in DEFAULT_CVF_PROCEEDINGS_URLS
    ]


def test_ecva_aggregate_page_selects_only_the_requested_official_year_section() -> None:
    html = """
    <h2>ECCV 2024</h2><dl><dt class='ptitle'><a href='papers/current.php'>Current</a></dt>
    <dd>Ada Lovelace</dd></dl>
    <h2>ECCV 2022</h2><dl><dt class='ptitle'><a href='papers/old.php'>Old</a></dt>
    <dd>Grace Hopper</dd></dl>
    """
    papers = parse_ecva_proceedings(html, 2024, "ECCV", "https://www.ecva.net/papers.php")

    assert [paper.title for paper in papers] == ["Current"]
    with pytest.raises(CollectorParseError, match="requested year 2025"):
        parse_ecva_proceedings(html, 2025, "ECCV", "https://www.ecva.net/papers.php")


def test_ecva_aggregate_without_year_evidence_fails_closed() -> None:
    html = """
    <dl><dt class='ptitle'><a href='papers/current.php'>Current</a></dt><dd>Ada</dd>
    <dt class='ptitle'><a href='papers/old.php'>Old</a></dt><dd>Grace</dd></dl>
    """

    with pytest.raises(CollectorParseError, match="unambiguous year marker"):
        parse_ecva_proceedings(html, 2024, "ECCV", "https://www.ecva.net/papers.php")


@pytest.mark.parametrize(
    "html",
    [
        """
        <h5>ECCV 2024</h5><dl><dt class='ptitle'><a href='papers/current.php'>Current</a></dt><dd>Ada</dd></dl>
        <a name='ECCV2022'></a><dl><dt class='ptitle'><a href='papers/old.php'>Old</a></dt><dd>Grace</dd></dl>
        """,
        """
        <div id='ECCV2024'>ECCV 2024</div><dl><dt class='ptitle'><a href='papers/current.php'>Current</a></dt><dd>Ada</dd></dl>
        <span>ECCV 2022</span><dl><dt class='ptitle'><a href='papers/old.php'>Old</a></dt><dd>Grace</dd></dl>
        """,
    ],
)
def test_ecva_year_marker_variants_end_sections_at_the_next_marker(html: str) -> None:
    papers = parse_ecva_proceedings(html, 2024, "ECCV", "https://www.ecva.net/papers.php")

    assert [paper.title for paper in papers] == ["Current"]


def test_cvf_supplied_partial_mapping_does_not_fallback_to_default_urls() -> None:
    html = (FIXTURES / "cvf_cvpr_2025.html").read_text(encoding="utf-8")
    http = RecordingTextHttpClient(html)
    custom_url = "https://openaccess.thecvf.com/custom-cvpr-2025"
    collector = CVFCollector(
        http,
        proceedings_urls={("CVPR", 2025): custom_url},
    )

    collector.collect(range(2024, 2027))

    assert http.urls == [custom_url]


@pytest.mark.parametrize(
    ("parser", "year", "venue", "proceedings_url", "html_template"),
    [
        (
            parse_cvf_proceedings,
            2025,
            "CVPR",
            "https://openaccess.thecvf.com/CVPR2025?day=all",
            '<dl><dt class="ptitle"><a href="{href}">Title</a></dt><dd>Ada Lovelace</dd></dl>',
        ),
        (
            parse_pmlr_proceedings,
            2025,
            "ICML",
            "https://proceedings.mlr.press/v267/",
            '<div class="paper"><p class="title"><a href="{href}">Title</a></p><span class="authors">Ada Lovelace</span></div>',
        ),
        (
            parse_ecva_proceedings,
            2024,
            "ECCV",
            "https://www.ecva.net/papers.php",
            '<h2>ECCV 2024</h2><dl><dt class="ptitle"><a href="{href}">Title</a></dt><dd>Ada Lovelace</dd></dl>',
        ),
    ],
)
@pytest.mark.parametrize(
    ("href", "message"),
    [
        ("https://example.org/paper", "official host"),
        ("javascript:alert(1)", "http or https"),
        ("https://[bad", "invalid"),
    ],
)
def test_official_html_collectors_reject_untrusted_or_malformed_paper_links(
    parser: object,
    year: int,
    venue: str,
    proceedings_url: str,
    html_template: str,
    href: str,
    message: str,
) -> None:
    with pytest.raises(CollectorParseError, match=message):
        parser(html_template.format(href=href), year, venue, proceedings_url)  # type: ignore[operator]


def test_registry_records_parse_errors_without_partial_candidates() -> None:
    malformed = CVFCollector(FixtureHttpClient(text_payload="<html></html>"))

    results = CollectorRegistry([malformed]).collect(range(2025, 2026))

    assert results[0].source == "cvf"
    assert results[0].candidates == []
    assert results[0].error is not None
    assert "missing" in results[0].error
