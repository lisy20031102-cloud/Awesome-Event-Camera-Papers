"""Deterministic bilingual Markdown rendering for the public paper indexes."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
import unicodedata

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from event_camera_papers.config import AppConfig, Venue
from event_camera_papers.models import Catalog, Paper, PublicationStatus, UpdateReport


@dataclass(frozen=True)
class RenderedVenue:
    """Papers grouped under one configured venue."""

    name: str
    papers: tuple[Paper, ...]


@dataclass(frozen=True)
class RenderedFamily:
    """A venue family in deterministic configured display order."""

    key: str
    venues: tuple[RenderedVenue, ...]


@dataclass(frozen=True)
class RenderedYear:
    """All rendered venue families for one publication year."""

    year: int
    families: tuple[RenderedFamily, ...]


_FAMILY_ORDER = {"conference": 0, "journal": 1, "other": 2}


def _escape_markdown(value: object) -> str:
    """Escape externally sourced text before interpolating it into Markdown.

    URLs are already validated by the canonical models and are intentionally
    not passed through this helper.  This function is only for display text,
    where escaping prevents a title, venue, tag, or future author field from
    injecting Markdown links, tables, code spans, or inline HTML.
    """

    normalized = "".join(
        " " if character.isspace() or unicodedata.category(character).startswith("C") else character
        for character in str(value)
    )
    escaped = " ".join(normalized.split()).replace("\\", "\\\\").replace("&", "&amp;")
    escaped = escaped.replace("<", "&lt;").replace(">", "&gt;")
    return "".join(
        f"\\{character}" if character in "[]()`|*_" else character for character in escaped
    )


def _templates() -> Environment:
    """Return the strict, whitespace-controlled template environment."""

    template_dir = files("event_camera_papers").joinpath("templates")
    environment = Environment(
        loader=FileSystemLoader(str(template_dir)),
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
        autoescape=False,
    )
    environment.filters["markdown_escape"] = _escape_markdown
    return environment


def _venue_lookup(config: AppConfig) -> dict[str, Venue]:
    return {
        label.casefold(): venue
        for venue in config.venues.venues
        for label in (venue.name, *venue.aliases)
    }


def _venue_sort_key(venue_name: str, venue_lookup: dict[str, Venue]) -> tuple[int, str]:
    venue = venue_lookup.get(venue_name.casefold())
    return (venue.priority if venue is not None else 1_000_000, venue_name.casefold())


def _family_key(venue_name: str, venue_lookup: dict[str, Venue]) -> str:
    venue = venue_lookup.get(venue_name.casefold())
    return venue.family if venue is not None else "other"


def group_catalog_papers(
    papers: Sequence[Paper], catalog: Catalog, config: AppConfig
) -> tuple[RenderedYear, ...]:
    """Group one catalog by descending year and configured family/venue priority."""

    venue_lookup = _venue_lookup(config)
    selected = [paper for paper in papers if catalog in paper.catalogs]
    years: list[RenderedYear] = []
    for year in sorted({paper.year for paper in selected}, reverse=True):
        by_family: dict[str, dict[str, list[Paper]]] = {}
        for paper in selected:
            if paper.year != year:
                continue
            family = _family_key(paper.venue, venue_lookup)
            by_family.setdefault(family, {}).setdefault(paper.venue, []).append(paper)
        families: list[RenderedFamily] = []
        for family_name in sorted(
            by_family, key=lambda key: (_FAMILY_ORDER.get(key, 99), key.casefold())
        ):
            venues = tuple(
                RenderedVenue(
                    name=venue_name,
                    papers=tuple(
                        sorted(
                            venue_papers,
                            key=lambda paper: (paper.title.casefold(), paper.id),
                        )
                    ),
                )
                for venue_name, venue_papers in sorted(
                    by_family[family_name].items(),
                    key=lambda item: _venue_sort_key(item[0], venue_lookup),
                )
            )
            families.append(RenderedFamily(key=family_name, venues=venues))
        years.append(RenderedYear(year=year, families=tuple(families)))
    return tuple(years)


def _public_papers(papers: Sequence[Paper]) -> tuple[Paper, ...]:
    return tuple(
        paper
        for paper in papers
        if paper.status in {PublicationStatus.ACCEPTED, PublicationStatus.PUBLISHED}
    )


def _context(papers: Sequence[Paper], config: AppConfig) -> dict[str, object]:
    public = _public_papers(papers)
    return {
        "papers": public,
        "event_camera_years": group_catalog_papers(public, Catalog.EVENT_CAMERA, config),
        "visual_snn_years": group_catalog_papers(public, Catalog.VISUAL_SNN, config),
        "event_camera_count": sum(Catalog.EVENT_CAMERA in paper.catalogs for paper in public),
        "visual_snn_count": sum(Catalog.VISUAL_SNN in paper.catalogs for paper in public),
        "total_count": len(public),
    }


def render_readmes(
    papers: Sequence[Paper], report: UpdateReport, config: AppConfig
) -> dict[Path, str]:
    """Render English and Chinese README artifacts from canonical papers.

    The renderer has no filesystem side effects.  The pipeline owns atomic
    replacement, allowing callers to compare output before writing it.
    """

    environment = _templates()
    context = _context(papers, config)
    outputs: dict[Path, str] = {}
    for template_name, output_name in (
        ("README.md.j2", "README.md"),
        ("README.zh-CN.md.j2", "README.zh-CN.md"),
    ):
        contents = environment.get_template(template_name).render(**context)
        outputs[Path(output_name)] = contents.rstrip() + "\n"
    return outputs
