import re

from event_camera_papers.normalization import (
    normalize_arxiv_id,
    normalize_doi,
    normalize_title,
    paper_id,
)


def test_normalizers_produce_stable_identity() -> None:
    assert (
        normalize_title("  EventGPT:  Event–Stream Understanding ")
        == "eventgpt event stream understanding"
    )
    assert normalize_doi("https://doi.org/10.1000/ABC") == "10.1000/abc"
    assert normalize_arxiv_id("arXiv:2412.00832v2") == "2412.00832"
    assert (
        paper_id("CVPR", 2025, "EventGPT: Event Stream Understanding")
        == "cvpr-2025-eventgpt-event-stream-understanding"
    )


def test_normalizers_handle_unicode_prefixes_and_versions() -> None:
    assert normalize_title("Ｅvent_Camera™") == "event cameratm"
    assert normalize_doi(" DOI: https://dx.doi.org/10.1000/ABC ") == "10.1000/abc"
    assert normalize_arxiv_id("https://arxiv.org/abs/2412.00832v12") == "2412.00832"


def test_paper_id_is_an_ascii_slug_when_title_contains_symbols() -> None:
    identifier = paper_id("CVPR", 2025, "C++ for Event Vision")

    assert re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", identifier)
    assert "++" not in identifier
    assert "--" not in identifier
    assert not identifier.startswith("-")
    assert not identifier.endswith("-")
