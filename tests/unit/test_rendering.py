from __future__ import annotations

from datetime import date
from pathlib import Path

from event_camera_papers.config import AppConfig, KeywordConfig, Venue, VenueConfig
from event_camera_papers.models import Catalog, Paper, PublicationStatus, UpdateReport
from event_camera_papers.rendering import render_readmes


def _config() -> AppConfig:
    return AppConfig(
        end_year=2026,
        venues=VenueConfig(
            venues=(
                Venue(name="CVPR", family="conference", priority=10),
                Venue(name="ICLR", family="conference", priority=20),
                Venue(name="Nature", family="journal", priority=100),
            )
        ),
        keywords=KeywordConfig(),
    )


def _paper(
    paper_id: str,
    title: str,
    year: int,
    venue: str,
    catalogs: set[Catalog],
    *,
    code_url: str | None = None,
    project_url: str | None = None,
) -> Paper:
    return Paper(
        id=paper_id,
        title=title,
        authors=["Ada Lovelace"],
        year=year,
        venue=venue,
        status=PublicationStatus.PUBLISHED,
        catalogs=catalogs,
        tasks={"Detection"} if paper_id == "overlap" else set(),
        modalities={"Event+RGB"} if paper_id == "overlap" else set(),
        paper_url=f"https://papers.example/{paper_id}",
        evidence_url=f"https://evidence.example/{paper_id}",
        code_url=code_url,
        project_url=project_url,
        sources={"official"},
        first_seen=date(2026, 7, 17),
        last_verified=date(2026, 7, 17),
    )


def _papers() -> list[Paper]:
    return [
        _paper(
            "visual",
            "Visual Spiking Recognition",
            2026,
            "ICLR",
            {Catalog.VISUAL_SNN},
            code_url="https://github.com/example/visual",
        ),
        _paper(
            "event",
            "Event Camera Reconstruction",
            2025,
            "Nature",
            {Catalog.EVENT_CAMERA},
        ),
        _paper(
            "overlap",
            "Event Spiking Detection",
            2025,
            "CVPR",
            {Catalog.EVENT_CAMERA, Catalog.VISUAL_SNN},
            project_url="https://project.example/overlap",
        ),
    ]


def test_render_readmes_matches_golden_files_and_is_deterministic() -> None:
    rendered = render_readmes(
        _papers(),
        UpdateReport(run_date=date(2026, 7, 17), status="success", added_ids=["overlap"]),
        _config(),
    )
    golden = Path(__file__).parents[1] / "golden"

    assert rendered[Path("README.md")] == (golden / "README.md").read_text(encoding="utf-8")
    assert rendered[Path("README.zh-CN.md")] == (golden / "README.zh-CN.md").read_text(
        encoding="utf-8"
    )
    assert (
        render_readmes(
            _papers(),
            UpdateReport(run_date=date(2026, 7, 17), status="success", added_ids=["overlap"]),
            _config(),
        )
        == rendered
    )
    assert all(
        contents.endswith("\n") and not contents.endswith("\n\n") for contents in rendered.values()
    )


def test_rendered_indexes_preserve_scope_order_and_safe_links() -> None:
    rendered = render_readmes(
        _papers(), UpdateReport(run_date=date(2026, 7, 17), status="success"), _config()
    )
    english = rendered[Path("README.md")]
    chinese = rendered[Path("README.zh-CN.md")]
    event_section = english.split("## Event Camera Papers\n", maxsplit=1)[1].split(
        "## Visual SNN Papers\n", maxsplit=1
    )[0]
    visual_section = english.split("## Visual SNN Papers\n", maxsplit=1)[1]

    assert english.count("Event Spiking Detection") == 2
    assert visual_section.index("## 2026") < visual_section.index("## 2025")
    assert event_section.index("#### CVPR") < event_section.index("#### Nature")
    assert english.count("[[code](https://github.com/example/visual)]") == 1
    assert "None" not in english
    assert "null" not in english
    assert "Event Spiking Detection" in chinese
    assert "事件脉冲检测" not in chinese


def test_rendering_is_independent_of_report_date_and_counts() -> None:
    first = render_readmes(
        _papers(),
        UpdateReport(run_date=date(2026, 7, 17), status="partial", added_ids=["overlap"]),
        _config(),
    )
    second = render_readmes(
        _papers(),
        UpdateReport(run_date=date(2026, 8, 1), status="success", updated_ids=["event"]),
        _config(),
    )

    assert first == second


def test_rendering_escapes_untrusted_markdown_display_text() -> None:
    malicious = _paper(
        "malicious",
        "Unsafe ](https://evil.example) | <script>`code`</script>",
        2026,
        "ICLR](https://evil.example)",
        {Catalog.EVENT_CAMERA},
    )
    rendered = render_readmes(
        [malicious], UpdateReport(run_date=date(2026, 7, 17), status="success"), _config()
    )

    for contents in rendered.values():
        assert "](https://evil.example)" not in contents
        assert (
            "Unsafe \\]\\(https://evil.example\\) \\| &lt;script&gt;\\`code\\`&lt;/script&gt;"
            in contents
        )
        assert "#### ICLR\\]\\(https://evil.example\\)" in contents


def test_rendering_normalizes_control_whitespace_in_display_text() -> None:
    unsafe = _paper(
        "controls",
        "Unsafe\r\n## Injected\u2028Heading\u2029After\x01",
        2026,
        "ICLR\r\n#### Evil",
        {Catalog.EVENT_CAMERA},
    ).model_copy(update={"tasks": {"Tag\r\n- Injected"}})
    rendered = render_readmes(
        [unsafe], UpdateReport(run_date=date(2026, 7, 17), status="success"), _config()
    )

    for contents in rendered.values():
        assert "Unsafe ## Injected Heading After" in contents
        assert "#### ICLR #### Evil" in contents
        assert "`Tag - Injected`" in contents
        assert "\r" not in contents
        assert "\u2028" not in contents
        assert "\u2029" not in contents
        assert "\n#### Evil" not in contents
        assert "\n- Injected" not in contents
