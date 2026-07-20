import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from event_camera_papers.collectors.arxiv import ArxivCollector, parse_arxiv_feed
from event_camera_papers.collectors.base import CollectorParseError, CollectorRegistry
from event_camera_papers.collectors.crossref import CrossrefCollector, parse_crossref_works
from event_camera_papers.collectors.dblp import DBLPCollector, parse_dblp_search
from event_camera_papers.collectors.openalex import OpenAlexCollector, parse_openalex_works
from event_camera_papers.models import PublicationStatus, SourceKind


FIXTURES = Path(__file__).parents[2] / "fixtures"
ALLOWED_CONTAINERS = {"Nature Machine Intelligence": "Nature Machine Intelligence"}


class CursorHttp:
    def __init__(self, pages: dict[str, object]) -> None:
        self.pages = pages
        self.urls: list[str] = []

    def get_json(self, url: str) -> object:
        self.urls.append(url)
        return self.pages[parse_qs(urlsplit(url).query)["cursor"][0]]


class FixtureHttp:
    def __init__(self, payload: object | None = None, text: str | None = None) -> None:
        self.payload = payload
        self.text = text
        self.urls: list[str] = []

    def get_json(self, url: str) -> object:
        self.urls.append(url)
        assert self.payload is not None
        return self.payload

    def get_text(self, url: str) -> str:
        self.urls.append(url)
        assert self.text is not None
        return self.text


class OffsetJsonHttp:
    def __init__(self, pages: dict[int, object]) -> None:
        self.pages = pages
        self.urls: list[str] = []

    def get_json(self, url: str) -> object:
        self.urls.append(url)
        return self.pages[int(parse_qs(urlsplit(url).query)["f"][0])]


class OffsetTextHttp:
    def __init__(self, pages: dict[int, str]) -> None:
        self.pages = pages
        self.urls: list[str] = []

    def get_text(self, url: str) -> str:
        self.urls.append(url)
        return self.pages[int(parse_qs(urlsplit(url).query)["start"][0])]


def arxiv_page(*, total: int, start: int, size: int, entries: str) -> str:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/">
  <opensearch:totalResults>{total}</opensearch:totalResults>
  <opensearch:startIndex>{start}</opensearch:startIndex>
  <opensearch:itemsPerPage>{size}</opensearch:itemsPerPage>
  {entries}
</feed>"""


def arxiv_entry(identifier: str, title: str, year: int) -> str:
    return f"""<entry>
  <id>http://arxiv.org/abs/{identifier}</id>
  <published>{year}-01-02T00:00:00Z</published>
  <title>{title}</title>
  <summary>Abstract.</summary>
  <author><name>Ada Lovelace</name></author>
</entry>"""


def dblp_page(*, total: int, hits: list[dict[str, object]]) -> dict[str, object]:
    return {"result": {"hits": {"@total": str(total), "hit": hits}}}


def dblp_hit(title: str, year: int) -> dict[str, object]:
    return {
        "info": {
            "title": title,
            "authors": {"author": ["Ada Lovelace"]},
            "year": str(year),
            "venue": "CVPR",
            "ee": f"https://example.org/{title.lower().replace(' ', '-')}",
        }
    }


def test_crossref_normalizes_doi_and_only_uses_allowed_doi_records_as_evidence() -> None:
    payload = json.loads((FIXTURES / "crossref_works.json").read_text(encoding="utf-8"))

    papers = parse_crossref_works(payload, 2025, ALLOWED_CONTAINERS)

    assert [paper.title for paper in papers] == ["Event Cameras in the Wild", "No DOI Event Paper"]
    verified, unverified = papers
    assert verified.doi == "10.1000/event.2025"
    assert verified.venue == "Nature Machine Intelligence"
    assert str(verified.evidence_url) == "https://doi.org/10.1000/event.2025"
    assert verified.claimed_status == PublicationStatus.PUBLISHED
    assert unverified.evidence_url is None
    assert unverified.claimed_status == PublicationStatus.UNVERIFIED


def test_crossref_cursor_pagination_uses_minimal_fields_and_stops_at_boundary() -> None:
    first = json.loads((FIXTURES / "crossref_works.json").read_text(encoding="utf-8"))
    second = {"message": {"items": [], "next-cursor": "done"}}
    http = CursorHttp({"*": first, "next-page": second})
    collector = CrossrefCollector(
        http, allowed_containers=ALLOWED_CONTAINERS, queries=("event camera",), page_size=2
    )

    papers = collector.collect(range(2025, 2026))

    assert [paper.title for paper in papers] == ["Event Cameras in the Wild", "No DOI Event Paper"]
    assert [parse_qs(urlsplit(url).query)["cursor"][0] for url in http.urls] == ["*", "next-page"]
    query = parse_qs(urlsplit(http.urls[0]).query)
    assert query["select"] == [
        "DOI,title,author,container-title,published-print,published-online,issued,URL"
    ]


def test_openalex_extracts_doi_and_authors_but_never_promotes_venue_claims() -> None:
    payload = json.loads((FIXTURES / "openalex_works.json").read_text(encoding="utf-8"))

    papers = parse_openalex_works(payload, 2025, ALLOWED_CONTAINERS)

    assert len(papers) == 1
    paper = papers[0]
    assert paper.authors == ["Ada Lovelace", "Grace Hopper"]
    assert paper.doi == "10.1000/openalex.event"
    assert paper.venue == "Nature Machine Intelligence"
    assert paper.evidence_url is None
    assert paper.source_kind == SourceKind.INDEX
    assert paper.claimed_status == PublicationStatus.UNVERIFIED


def test_openalex_cursor_pagination_stops_when_the_cursor_repeats() -> None:
    first = json.loads((FIXTURES / "openalex_works.json").read_text(encoding="utf-8"))
    first["meta"] = {"next_cursor": "same"}
    http = CursorHttp({"*": first, "same": first})
    collector = OpenAlexCollector(
        http, allowed_containers=ALLOWED_CONTAINERS, queries=("event camera",), page_size=1
    )

    papers = collector.collect(range(2025, 2026))

    assert [paper.title for paper in papers] == ["Indexed Event Vision"]
    assert len(http.urls) == 2
    assert parse_qs(urlsplit(http.urls[0]).query)["select"] == [
        "id,doi,title,publication_date,authorships,primary_location"
    ]


def test_dblp_preserves_venue_claim_without_official_proof() -> None:
    payload = json.loads((FIXTURES / "dblp_search.json").read_text(encoding="utf-8"))

    papers = parse_dblp_search(payload, range(2025, 2026), {"CVPR": "CVPR"})

    assert len(papers) == 1
    paper = papers[0]
    assert paper.venue == "CVPR"
    assert paper.source_kind == SourceKind.INDEX
    assert paper.evidence_url is None
    assert paper.claimed_status == PublicationStatus.UNVERIFIED


def test_arxiv_normalizes_revision_and_always_remains_an_unverified_preprint() -> None:
    feed = (FIXTURES / "arxiv_feed.xml").read_text(encoding="utf-8")

    papers = parse_arxiv_feed(feed, range(2025, 2026))

    assert len(papers) == 1
    paper = papers[0]
    assert paper.arxiv_id == "2501.01234"
    assert paper.source_kind == SourceKind.PREPRINT
    assert paper.claimed_status == PublicationStatus.UNVERIFIED
    assert paper.evidence_url is None


def test_arxiv_paginates_atom_results_and_merges_later_records() -> None:
    http = OffsetTextHttp(
        {
            0: arxiv_page(
                total=3,
                start=0,
                size=2,
                entries=(
                    arxiv_entry("2501.00001v2", "First Event Paper", 2025)
                    + arxiv_entry("2401.00001v1", "Old Paper", 2024)
                ),
            ),
            2: arxiv_page(
                total=3,
                start=2,
                size=2,
                entries=arxiv_entry("2501.00002v1", "Later Event Paper", 2025),
            ),
        }
    )
    collector = ArxivCollector(http, queries=("event camera",), page_size=2)

    papers = collector.collect(range(2025, 2026))

    assert [paper.title for paper in papers] == ["First Event Paper", "Later Event Paper"]
    assert [parse_qs(urlsplit(url).query)["start"][0] for url in http.urls] == ["0", "2"]
    assert all(paper.source_kind == SourceKind.PREPRINT for paper in papers)
    assert all(paper.claimed_status == PublicationStatus.UNVERIFIED for paper in papers)


def test_arxiv_stops_when_a_server_repeats_a_page() -> None:
    repeated = arxiv_page(
        total=4,
        start=0,
        size=2,
        entries=arxiv_entry("2501.00003v1", "Repeated Event Paper", 2025),
    )
    http = OffsetTextHttp({0: repeated, 2: repeated})

    papers = ArxivCollector(http, queries=("event camera",), page_size=2).collect(range(2025, 2026))

    assert [paper.title for paper in papers] == ["Repeated Event Paper"]
    assert len(http.urls) == 2


def test_arxiv_uses_requested_page_size_when_opensearch_metadata_is_absent() -> None:
    first = arxiv_page(
        total=2,
        start=0,
        size=2,
        entries=arxiv_entry("2501.00004v1", "Fallback First", 2025)
        + arxiv_entry("2501.00005v1", "Fallback Later", 2025),
    ).replace(
        "  <opensearch:totalResults>2</opensearch:totalResults>\n"
        "  <opensearch:startIndex>0</opensearch:startIndex>\n"
        "  <opensearch:itemsPerPage>2</opensearch:itemsPerPage>\n",
        "",
    )
    second = arxiv_page(total=0, start=2, size=2, entries="").replace(
        "  <opensearch:totalResults>0</opensearch:totalResults>\n"
        "  <opensearch:startIndex>2</opensearch:startIndex>\n"
        "  <opensearch:itemsPerPage>2</opensearch:itemsPerPage>\n",
        "",
    )
    http = OffsetTextHttp({0: first, 2: second})

    papers = ArxivCollector(http, queries=("event camera",), page_size=2).collect(range(2025, 2026))

    assert [paper.title for paper in papers] == ["Fallback First", "Fallback Later"]
    assert [parse_qs(urlsplit(url).query)["start"][0] for url in http.urls] == ["0", "2"]


def test_dblp_paginates_offsets_and_keeps_later_year_matches() -> None:
    http = OffsetJsonHttp(
        {
            0: dblp_page(total=2, hits=[dblp_hit("Old CVPR Paper", 2023)]),
            1: dblp_page(total=2, hits=[dblp_hit("Later CVPR Event Paper", 2025)]),
        }
    )
    collector = DBLPCollector(
        http, allowed_venues={"CVPR": "CVPR"}, queries=("event camera",), page_size=1
    )

    papers = collector.collect(range(2025, 2026))

    assert [paper.title for paper in papers] == ["Later CVPR Event Paper"]
    assert [parse_qs(urlsplit(url).query)["f"][0] for url in http.urls] == ["0", "1"]
    assert papers[0].claimed_status == PublicationStatus.UNVERIFIED


def test_dblp_zero_total_allows_the_normal_response_without_a_hit_field() -> None:
    assert parse_dblp_search({"result": {"hits": {"@total": "0"}}}, range(2025, 2026), ()) == []


def test_dblp_stops_when_a_server_repeats_the_same_nonempty_page() -> None:
    repeated = dblp_page(total=4, hits=[dblp_hit("Repeated DBLP Paper", 2025)])
    http = OffsetJsonHttp({0: repeated, 1: repeated})
    collector = DBLPCollector(
        http, allowed_venues={"CVPR": "CVPR"}, queries=("event camera",), page_size=1
    )

    papers = collector.collect(range(2025, 2026))

    assert [paper.title for paper in papers] == ["Repeated DBLP Paper"]
    assert [parse_qs(urlsplit(url).query)["f"][0] for url in http.urls] == ["0", "1"]


def test_discovery_collectors_keep_decode_errors_isolated_by_registry() -> None:
    malformed = DBLPCollector(FixtureHttp(payload={"result": "invalid"}), queries=("event camera",))

    result = CollectorRegistry([malformed]).collect(range(2025, 2026))[0]

    assert result.candidates == []
    assert result.error is not None
    assert "DBLP" in result.error


@pytest.mark.parametrize(
    ("parser", "payload", "message"),
    [
        (parse_crossref_works, {"message": {"items": "bad"}}, "Crossref"),
        (parse_openalex_works, {"results": "bad"}, "OpenAlex"),
        (parse_dblp_search, {"result": {"hits": {"hit": "bad"}}}, "DBLP"),
        (parse_arxiv_feed, "<feed><entry>", "arXiv"),
    ],
)
def test_discovery_parsers_report_descriptive_errors(
    parser: object, payload: object, message: str
) -> None:
    with pytest.raises(CollectorParseError, match=message):
        if parser is parse_crossref_works or parser is parse_openalex_works:
            parser(payload, 2025, ALLOWED_CONTAINERS)  # type: ignore[operator]
        elif parser is parse_dblp_search:
            parser(payload, range(2025, 2026), {"CVPR": "CVPR"})  # type: ignore[operator]
        else:
            parser(payload, range(2025, 2026))  # type: ignore[operator]
