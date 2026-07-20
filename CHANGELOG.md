# Changelog

All notable changes to this project are documented in this file.

## [Unreleased]

## [0.1.0] - 2026-07-17

### Added

- A Python 3.12 curation pipeline for two independent, overlapping catalogs:
  standard Event Camera papers and visual-task Spiking Neural Network (SNN)
  papers.
- Source adapters for CVF, ECVA, OpenReview, PMLR, Crossref, OpenAlex, DBLP,
  and arXiv, with normalized metadata, deterministic classification,
  deduplication, verification, link diagnostics, and schema-validated YAML.
- Deterministic English and Chinese Awesome lists. Original paper titles remain
  in English in both renderings.
- An audited bounded seed of 45 officially published CVPR papers from
  2024–2026 (34 Event Camera memberships, 14 Visual SNN memberships, and 3
  overlaps). It is deliberately not an exhaustive cross-venue backfill.
- Tests for models, collectors, pipeline behavior, rendering, canonical data,
  workflows, and bounded live-source reporting; Ruff and strict mypy quality
  gates.
- GitHub Actions CI, monthly non-destructive link checks, and a monthly
  09:17 Asia/Shanghai update workflow that opens or refreshes a reviewable PR
  and never auto-merges it.

### Fixed

- Hardened monthly report paths against absolute paths, traversal, symlink
  parents and targets, non-Markdown outputs, and writes outside the monthly
  report directory.
- Made ECVA year detection fail closed when a page has no verifiable year
  section or per-paper year marker.
- Prevented authenticated, hooked, or custom-header HTTP requests from using
  the URL-only response cache.
- Preserved existing canonical papers when incoming stable identifiers
  collide, routing conflicts to the review queue instead of overwriting data.
- Removed the installed `render` and `validate` commands' dependency on
  repository-only test fixtures.

### Notes

- Only records with official acceptance or publication evidence are rendered
  publicly. Discovery-only and unresolved records stay in the review queue.
- The live-source harness has a strict request/time budget. A source outage is
  recorded as a structured error and never becomes a publication claim.
