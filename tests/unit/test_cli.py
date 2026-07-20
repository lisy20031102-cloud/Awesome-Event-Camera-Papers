from __future__ import annotations

from pathlib import Path
import shutil

import pytest
from typer.testing import CliRunner

import event_camera_papers.cli as cli
from event_camera_papers.cli import app


def _project_root(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    source = Path(__file__).resolve().parents[2]
    for relative in (Path("config"), Path("data"), Path("tests") / "fixtures"):
        destination = root / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(source / relative, destination)
    return root


def test_validate_and_offline_update_use_project_fixtures(tmp_path: Path) -> None:
    root = _project_root(tmp_path)
    runner = CliRunner()

    validated = runner.invoke(app, ["validate", "--output-root", str(root)])
    updated = runner.invoke(
        app,
        [
            "update",
            "--from-year",
            "2024",
            "--to-year",
            "2026",
            "--offline",
            "--output-root",
            str(root),
        ],
    )

    assert validated.exit_code == 0, validated.stdout
    assert updated.exit_code == 0, updated.stdout
    assert "offline fixture collectors" in updated.stdout
    assert (root / "data" / "review_queue.yml").read_text(
        encoding="utf-8"
    ) == "version: 1\nitems: []\n"


def test_render_and_validate_do_not_require_project_fixtures(tmp_path: Path) -> None:
    root = _project_root(tmp_path)
    shutil.rmtree(root / "tests")
    runner = CliRunner()

    rendered = runner.invoke(app, ["render", "--output-root", str(root)])
    validated = runner.invoke(app, ["validate", "--output-root", str(root)])

    assert rendered.exit_code == 0, rendered.stdout
    assert validated.exit_code == 0, validated.stdout


def test_update_rejects_reversed_year_range(tmp_path: Path) -> None:
    runner = CliRunner()

    result = runner.invoke(
        app,
        [
            "update",
            "--from-year",
            "2026",
            "--to-year",
            "2024",
            "--output-root",
            str(tmp_path),
        ],
    )

    assert result.exit_code == 2
    assert "from-year must be less than or equal to to-year" in result.stdout


def test_update_rejects_non_report_destination_before_building_or_mutating(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _project_root(tmp_path)
    before = (root / "data" / "papers.yml").read_bytes()
    called = False

    def fail_if_built(*_args: object, **_kwargs: object) -> object:
        nonlocal called
        called = True
        raise AssertionError("pipeline must not be built")

    monkeypatch.setattr(cli, "build_pipeline", fail_if_built)
    result = CliRunner().invoke(
        app,
        ["update", "--offline", "--report-path", "data/papers.yml", "--output-root", str(root)],
    )

    assert result.exit_code == 2
    assert "report_path" in result.stdout
    assert not called
    assert (root / "data" / "papers.yml").read_bytes() == before


def test_update_rejects_internal_report_symlink_before_building_or_mutating(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, make_symlink
) -> None:
    root = _project_root(tmp_path)
    before = (root / "data" / "papers.yml").read_bytes()
    monthly = root / "reports" / "monthly"
    monthly.mkdir(parents=True)
    make_symlink(monthly / "2026-07.md", root / "data" / "papers.yml")
    called = False

    def fail_if_built(*_args: object, **_kwargs: object) -> object:
        nonlocal called
        called = True
        raise AssertionError("pipeline must not be built")

    monkeypatch.setattr(cli, "build_pipeline", fail_if_built)
    result = CliRunner().invoke(
        app,
        [
            "update",
            "--offline",
            "--run-date",
            "2026-07-01",
            "--report-path",
            "reports/monthly/2026-07.md",
            "--output-root",
            str(root),
        ],
    )

    assert result.exit_code == 2
    assert "report_path" in result.stdout
    assert not called
    assert (root / "data" / "papers.yml").read_bytes() == before


@pytest.mark.parametrize("cache_dir", ["../outside-cache", "/tmp/outside-cache"])
def test_refresh_cache_rejects_non_local_paths_before_deletion(
    tmp_path: Path, cache_dir: str
) -> None:
    root = _project_root(tmp_path)
    outside = tmp_path / "outside-cache"
    outside.mkdir()
    sentinel = outside / "keep.txt"
    sentinel.write_text("keep", encoding="utf-8")
    settings = root / "config" / "settings.yml"
    settings.write_text(
        settings.read_text(encoding="utf-8").replace(".cache/http", cache_dir), encoding="utf-8"
    )

    result = CliRunner().invoke(
        app,
        ["update", "--offline", "--refresh-cache", "--output-root", str(root)],
    )

    assert result.exit_code == 2
    assert "cache_dir" in result.stdout
    assert sentinel.read_text(encoding="utf-8") == "keep"


def test_refresh_cache_rejects_symlink_escaping_output_root(tmp_path: Path, make_symlink) -> None:
    root = _project_root(tmp_path)
    outside = tmp_path / "outside-cache"
    outside.mkdir()
    sentinel = outside / "keep.txt"
    sentinel.write_text("keep", encoding="utf-8")
    make_symlink(root / ".cache", outside, True)
    settings = root / "config" / "settings.yml"
    settings.write_text(
        settings.read_text(encoding="utf-8").replace(".cache/http", ".cache"), encoding="utf-8"
    )

    result = CliRunner().invoke(
        app,
        ["update", "--offline", "--refresh-cache", "--output-root", str(root)],
    )

    assert result.exit_code == 2
    assert "cache_dir" in result.stdout
    assert sentinel.read_text(encoding="utf-8") == "keep"


def test_link_check_uses_canonical_data_without_writing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _project_root(tmp_path)
    papers_before = (root / "data" / "papers.yml").read_text(encoding="utf-8")
    monkeypatch.setattr(cli, "check_links", lambda _paper: [])

    result = CliRunner().invoke(app, ["link-check", "--output-root", str(root)])

    assert result.exit_code == 0, result.stdout
    assert "Checked 0 link(s); broken=0." in result.stdout
    assert (root / "data" / "papers.yml").read_text(encoding="utf-8") == papers_before


def test_production_registry_respects_enabled_collectors_and_explicit_arxiv_policy(
    tmp_path: Path,
) -> None:
    root = _project_root(tmp_path)
    (root / "config" / "venues.yml").write_text(
        "venues:\n"
        "  - name: CVPR\n"
        "    aliases: []\n"
        "    family: conference\n"
        "    priority: 1\n"
        "    enabled_collectors: [crossref]\n",
        encoding="utf-8",
    )
    (root / "config" / "settings.yml").write_text(
        "start_year: 2024\nend_year: 2026\ncache_dir: .cache/http\ndiscovery_collectors: []\n",
        encoding="utf-8",
    )

    pipeline = cli.build_pipeline(root, current_year=2026)
    collectors = pipeline._collectors.collectors

    assert [collector.name for collector in collectors] == ["crossref"]
    assert getattr(collectors[0], "queries") == (
        "event camera",
        "frame-event",
        "event-based vision",
        "DVS",
        "DAVIS",
        "ATIS",
        "neuromorphic vision",
        "spike camera",
        "spiking neural network",
        "spiking neural networks",
        "spiking vision",
    )
