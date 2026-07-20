"""Typed, immutable configuration for paper collection and curation."""

from pathlib import Path
from typing import Any, Literal, cast

import yaml  # type: ignore[import-untyped]
from pydantic import BaseModel, ConfigDict, Field, model_validator


class Venue(BaseModel):
    """One approved publication venue and its collection metadata."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(min_length=1)
    aliases: tuple[str, ...] = ()
    family: Literal["conference", "journal"]
    priority: int = Field(ge=0)
    enabled_collectors: tuple[str, ...] = ()


class VenueConfig(BaseModel):
    """Approved venues in their deterministic display order."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    venues: tuple[Venue, ...] = ()


class KeywordConfig(BaseModel):
    """Positive and negative terms used by deterministic classification."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    event_camera: tuple[str, ...] = ()
    visual_snn: tuple[str, ...] = ()
    visual_snn_title_overrides: tuple[str, ...] = ()
    vision: tuple[str, ...] = ()
    negative: tuple[str, ...] = ()


class AppConfig(BaseModel):
    """Resolved application configuration.

    ``end_year`` is always an integer: :func:`load_config` resolves ``auto``
    against the explicitly supplied runtime year before building this model.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    start_year: int = Field(default=2024, ge=2024)
    end_year: int = Field(ge=2024)
    timeout_seconds: int = Field(default=20, gt=0)
    concurrency: int = Field(default=4, ge=1)
    retries: int = Field(default=3, ge=0)
    title_similarity: int = Field(default=96, ge=0, le=100)
    cache_dir: Path = Path(".cache/http")
    discovery_collectors: tuple[str, ...] = ()
    venues: VenueConfig
    keywords: KeywordConfig

    @model_validator(mode="after")
    def validate_year_range(self) -> "AppConfig":
        if self.end_year < self.start_year:
            raise ValueError("end_year must be greater than or equal to start_year")
        return self

    def year_is_in_scope(self, year: int) -> bool:
        """Return whether a candidate year is permitted by this runtime window."""

        return self.start_year <= year <= self.end_year


def _read_yaml(path: Path) -> dict[str, object]:
    with path.open(encoding="utf-8") as file:
        loaded: Any = yaml.safe_load(file)
    if loaded is None:
        return {}
    if not isinstance(loaded, dict):
        raise ValueError(f"configuration file must contain a mapping: {path}")
    if not all(isinstance(key, str) for key in loaded):
        raise ValueError(f"configuration keys must be strings: {path}")
    return cast(dict[str, object], loaded)


def load_config(path: Path | str, *, current_year: int) -> AppConfig:
    """Load and validate the three configuration files rooted at ``path``."""

    root = Path(path)
    settings = _read_yaml(root / "settings.yml")
    raw_end_year = settings.get("end_year", "auto")
    if raw_end_year == "auto":
        settings["end_year"] = current_year

    return AppConfig.model_validate(
        {
            **settings,
            "venues": VenueConfig.model_validate(_read_yaml(root / "venues.yml")),
            "keywords": KeywordConfig.model_validate(_read_yaml(root / "keywords.yml")),
        }
    )
