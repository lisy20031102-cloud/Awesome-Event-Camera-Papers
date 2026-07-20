from pathlib import Path

import pytest
from pydantic import ValidationError

from event_camera_papers.config import load_config


def write_config(root: Path, settings: str = "start_year: 2024\nend_year: auto\n") -> None:
    (root / "settings.yml").write_text(settings, encoding="utf-8")
    (root / "venues.yml").write_text("venues: []\n", encoding="utf-8")
    (root / "keywords.yml").write_text(
        "event_camera: []\nvisual_snn: []\nvision: []\nnegative: []\n", encoding="utf-8"
    )


def test_load_config_resolves_auto_end_year(tmp_path: Path) -> None:
    write_config(tmp_path)

    config = load_config(tmp_path, current_year=2026)

    assert config.start_year == 2024
    assert config.end_year == 2026


def test_load_config_rejects_invalid_year_range(tmp_path: Path) -> None:
    write_config(tmp_path, "start_year: 2026\nend_year: 2025\n")

    with pytest.raises(ValidationError, match="end_year"):
        load_config(tmp_path, current_year=2026)


def test_config_enforces_its_configured_year_window(tmp_path: Path) -> None:
    write_config(tmp_path, "start_year: 2024\nend_year: 2026\n")
    config = load_config(tmp_path, current_year=2026)

    assert config.year_is_in_scope(2024)
    assert config.year_is_in_scope(2026)
    assert not config.year_is_in_scope(2027)


def test_load_config_rejects_unknown_keys_and_is_immutable(tmp_path: Path) -> None:
    write_config(tmp_path, "start_year: 2024\nend_year: 2026\nunexpected: value\n")

    with pytest.raises(ValidationError, match="unexpected"):
        load_config(tmp_path, current_year=2026)

    write_config(tmp_path)
    config = load_config(tmp_path, current_year=2026)
    with pytest.raises(ValidationError, match="frozen"):
        config.start_year = 2025
