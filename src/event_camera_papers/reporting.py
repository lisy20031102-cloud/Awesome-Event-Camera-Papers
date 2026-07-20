"""Deterministic, project-local Markdown reports for scheduled curation runs."""

from pathlib import Path
import re

from event_camera_papers.models import UpdateReport


_SECRET_VALUE = re.compile(r"(?i)\b(authorization|token|api[_-]?key|password)\s*(?:=|:)\s*[^\s|&]+")
_REPORT_DIRECTORY = Path("reports") / "monthly"
_DETAIL_LIMIT = 20
_SAFE_REPORT_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*\.md$")


def _safe(value: str) -> str:
    return _SECRET_VALUE.sub(lambda match: f"{match.group(1)}=[redacted]", value)


def resolve_report_path(root: Path, requested: Path | None, report: UpdateReport) -> Path:
    """Resolve a report target without permitting writes outside ``root``."""

    root = root.resolve()
    relative = requested or _REPORT_DIRECTORY / f"{report.run_date:%Y-%m}.md"
    if (
        relative.is_absolute()
        or ".." in relative.parts
        or relative.parent != _REPORT_DIRECTORY
        or relative.suffix != ".md"
        or not _SAFE_REPORT_NAME.fullmatch(relative.name)
    ):
        raise ValueError("report_path must be a reports/monthly/<name>.md file")
    reports_dir = root / "reports"
    monthly_dir = reports_dir / "monthly"
    for component in (reports_dir, monthly_dir):
        if component.is_symlink() or (component.exists() and not component.is_dir()):
            raise ValueError("report_path directory must be a real reports/monthly directory")
    if monthly_dir.resolve(strict=False) != monthly_dir:
        raise ValueError("report_path directory must not traverse symlinks")
    target = monthly_dir / relative.name
    if target.is_symlink() or (target.exists() and not target.is_file()):
        raise ValueError("report_path target must be a regular non-symlink file")
    return target


def _details(report: UpdateReport, key: str) -> list[dict[str, str]]:
    value = report.metadata.get(key, [])
    if not isinstance(value, list):
        return []
    details: list[dict[str, str]] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        title = item.get("title")
        reason = item.get("reason")
        if isinstance(title, str) and isinstance(reason, str):
            details.append({"title": title, "reason": reason})
    return sorted(details, key=lambda item: (item["title"].casefold(), item["reason"]))


def _detail_lines(heading: str, details: list[dict[str, str]]) -> list[str]:
    lines = ["", heading, ""]
    if not details:
        return [*lines, "None."]
    for item in details[:_DETAIL_LIMIT]:
        lines.append(f"- {_safe(item['title'])} — {_safe(item['reason'])}")
    remaining = len(details) - _DETAIL_LIMIT
    if remaining > 0:
        lines.append(f"- ... {remaining} more")
    return lines


def render_monthly_report(report: UpdateReport) -> str:
    """Render stable human and PR-friendly source health without secrets."""

    lines = [
        "# Monthly paper update report",
        "",
        f"- Run date: {report.run_date.isoformat()}",
        f"- Status: {report.status}",
        f"- Added IDs: {', '.join(sorted(report.added_ids)) or 'none'}",
        f"- Updated IDs: {', '.join(sorted(report.updated_ids)) or 'none'}",
        f"- Duplicate candidates: {report.duplicate_count}",
        f"- Review queue items: {report.review_count}",
        f"- Broken-paper records: {len(report.broken_links)}",
        "",
        "## Source health",
        "",
        "| Source | Status | Candidates | Error |",
        "| --- | --- | ---: | --- |",
    ]
    for source in sorted(report.source_results, key=lambda item: item.source.casefold()):
        status = "error" if source.error else "ok"
        error = _safe(source.error or "").replace("|", "\\|").replace("\n", " ")
        lines.append(f"| {source.source} | {status} | {len(source.candidates)} | {error} |")
    if not report.source_results:
        lines.append("| none | ok | 0 | |")
    lines.extend(_detail_lines("## Rejected candidates", _details(report, "rejected_candidates")))
    lines.extend(_detail_lines("## Unresolved review items", _details(report, "review_items")))
    lines.extend(["", "## Broken links", ""])
    if report.broken_links:
        for paper_id in sorted(report.broken_links):
            lines.append(f"### {paper_id}")
            lines.append("")
            for url in sorted(set(report.broken_links[paper_id])):
                lines.append(f"- {_safe(url)}")
            lines.append("")
    else:
        lines.append("None.")
    return "\n".join(lines).rstrip() + "\n"


def write_monthly_report(root: Path, requested: Path | None, report: UpdateReport) -> Path:
    """Write the exact deterministic report used by the monthly PR body."""

    target = resolve_report_path(root, requested, report)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(render_monthly_report(report), encoding="utf-8")
    return target
