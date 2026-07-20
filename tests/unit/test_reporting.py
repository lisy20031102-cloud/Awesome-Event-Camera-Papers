from datetime import date
from pathlib import Path

import pytest

from event_camera_papers.models import SourceResult, UpdateReport
from event_camera_papers.reporting import (
    render_monthly_report,
    resolve_report_path,
    write_monthly_report,
)


def test_monthly_report_is_deterministic_and_includes_source_health(tmp_path: Path) -> None:
    report = UpdateReport(
        run_date=date(2026, 7, 1),
        status="partial",
        added_ids=["b", "a"],
        duplicate_count=2,
        review_count=3,
        source_results=[
            SourceResult(source="arxiv", error="offline"),
            SourceResult(source="cvf", candidates=[]),
        ],
        broken_links={"a": ["https://example.test/b", "https://example.test/a"]},
    )

    path = write_monthly_report(tmp_path, None, report)

    assert path == tmp_path / "reports" / "monthly" / "2026-07.md"
    contents = path.read_text(encoding="utf-8")
    assert "- Status: partial" in contents
    assert "- Added IDs: a, b" in contents
    assert "| arxiv | error | 0 | offline |" in contents
    assert contents.index("https://example.test/a") < contents.index("https://example.test/b")


@pytest.mark.parametrize(
    "path",
    [
        Path("../outside.md"),
        Path("/tmp/outside.md"),
        Path("data/papers.yml"),
        Path("reports/monthly"),
        Path("reports/monthly/nested/report.md"),
        Path("reports/monthly/report.txt"),
    ],
)
def test_report_path_cannot_escape_output_root(tmp_path: Path, path: Path) -> None:
    report = UpdateReport(run_date=date(2026, 7, 1), status="success")

    with pytest.raises(ValueError, match="report_path"):
        resolve_report_path(tmp_path, path, report)


def test_report_path_rejects_a_monthly_directory_symlink_escape(
    tmp_path: Path, make_symlink
) -> None:
    outside = tmp_path.parent / "outside"
    outside.mkdir()
    reports = tmp_path / "reports"
    reports.mkdir()
    make_symlink(reports / "monthly", outside, True)
    report = UpdateReport(run_date=date(2026, 7, 1), status="success")

    with pytest.raises(ValueError, match="report_path"):
        resolve_report_path(tmp_path, Path("reports/monthly/2026-07.md"), report)


def test_report_path_rejects_an_internal_file_symlink(tmp_path: Path, make_symlink) -> None:
    monthly = tmp_path / "reports" / "monthly"
    monthly.mkdir(parents=True)
    protected = tmp_path / "data" / "papers.yml"
    protected.parent.mkdir()
    protected.write_text("protected", encoding="utf-8")
    make_symlink(monthly / "2026-07.md", protected)
    report = UpdateReport(run_date=date(2026, 7, 1), status="success")

    with pytest.raises(ValueError, match="report_path"):
        resolve_report_path(tmp_path, Path("reports/monthly/2026-07.md"), report)
    assert protected.read_text(encoding="utf-8") == "protected"


def test_monthly_report_includes_bounded_rejections_and_review_reasons() -> None:
    report = UpdateReport(
        run_date=date(2026, 7, 1),
        status="success",
        metadata={
            "rejected_candidates": [
                {"title": "Zed token=secret", "reason": "out_of_scope"},
                {"title": "Alpha", "reason": "out_of_scope"},
            ],
            "review_items": [
                {"title": "Unresolved", "reason": "missing_venue, no_qualifying_evidence"}
            ],
        },
    )

    rendered = render_monthly_report(report)

    assert rendered.index("Alpha") < rendered.index("Zed")
    assert "token=[redacted]" in rendered
    assert "Unresolved — missing_venue, no_qualifying_evidence" in rendered


def test_monthly_report_caps_long_detail_lists_deterministically() -> None:
    report = UpdateReport(
        run_date=date(2026, 7, 1),
        status="success",
        metadata={
            "rejected_candidates": [
                {"title": f"Title {index:02d}", "reason": "out_of_scope"} for index in range(22)
            ]
        },
    )

    rendered = render_monthly_report(report)

    assert "Title 00" in rendered
    assert "Title 19" in rendered
    assert "Title 20" not in rendered
    assert "- ... 2 more" in rendered
