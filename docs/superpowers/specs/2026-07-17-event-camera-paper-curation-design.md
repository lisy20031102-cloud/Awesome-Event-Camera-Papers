# Awesome Event Camera Papers — Design Specification

**Date:** 2026-07-17  
**Status:** Approved  
**Target repository:** `lisy20031102-cloud/Awesome-Event-Camera-Papers`

## Purpose

Build a trustworthy Awesome-style repository that automatically discovers, verifies, classifies, deduplicates, and publishes papers about event cameras and visual spiking neural networks. The initial catalog covers 2024–2026; scheduled updates continue from 2024 through the current year.

## Goals

- Catalog peer-reviewed event-camera papers from major conferences and journals.
- Catalog peer-reviewed visual SNN papers, including papers without event-camera input.
- Generate an English `README.md` and Chinese `README.zh-CN.md`.
- Prefer official venue and publisher sources.
- Keep uncertain candidates outside the public list.
- Run monthly on day 1 at 09:17 Asia/Shanghai and create a reviewable pull request.
- Keep the pipeline deterministic, testable, and extensible.

## Non-goals

- Hosting paper PDFs.
- Treating arXiv claims as proof of conference acceptance.
- Translating original paper titles.
- Automatically merging scheduled pull requests.
- Using an LLM as the final authority for venue verification.
- Cataloging non-visual SNN research, NLP event detection, or generic time-series event prediction.

## Catalog Scope

### Event Camera Papers

Include work whose input, sensor, dataset, or primary system contribution uses a standard event camera or closely related event-vision sensor, including DVS, DAVIS, ATIS, neuromorphic vision sensors, and event-frame multimodal systems.

Representative topics include detection, tracking, recognition, reconstruction, optical flow, depth, SLAM, odometry, 3D/4D reconstruction, neural rendering, generative modeling, datasets, calibration, sensor design, and event-driven robotics.

### Visual SNN Papers

Include work whose main contribution applies spiking neural networks to a visual task. Event-camera input is not required.

Exclude work exclusively about language, audio, graph learning, non-visual reinforcement learning, neuroscience modeling without a visual task, or generic SNN optimization without a demonstrated visual application.

### Overlap

A paper may carry both `event-camera` and `visual-snn` memberships. It is stored once in the canonical dataset and rendered in both README indexes.

### Publication Status

The public README contains only papers with status `accepted` or `published`, supported by an official venue, proceedings, publisher, or DOI record. Candidates with status `unverified`, including arXiv-only papers and papers whose claimed venue cannot be confirmed, go to `data/review_queue.yml`.

## Venues and Sources

### Initial Conference Coverage

- Vision: CVPR, ICCV, ECCV, WACV, BMVC.
- Machine learning and AI: ICLR, ICML, NeurIPS, AAAI, IJCAI.
- Multimedia and robotics: ACM MM, CoRL, ICRA, IROS, RSS.

### Initial Journal Coverage

- Nature, Science, and Cell.
- Nature Machine Intelligence, Nature Communications, Nature Electronics, Scientific Reports, and other relevant Nature-family journals.
- TPAMI, IJCV, TNNLS, TRO, RA-L, and Pattern Recognition.

### Source Priority

1. Official conference proceedings, accepted-paper lists, or publisher pages.
2. Official venue platforms such as CVF Open Access, OpenReview, PMLR, and ECVA.
3. DOI metadata from Crossref.
4. Discovery metadata from OpenAlex, DBLP, and arXiv.
5. Optional metadata enrichment from other public sources.

Lower-priority sources may discover or enrich candidates but cannot override contradictory official evidence.

## Architecture

The Python 3.12 package has six isolated components.

### Collectors

Each adapter implements a shared collector interface and returns `PaperCandidate` records. Initial adapters cover OpenReview, CVF, PMLR, ECVA-compatible pages, Crossref, OpenAlex, DBLP, and arXiv. A collector failure does not stop other collectors.

### Verification

The verifier assigns `accepted`, `published`, or `unverified` and records at least one evidence URL for accepted or published papers.

### Classification

The classifier independently calculates event-camera and visual-SNN relevance from deterministic title and abstract rules, positive and negative keywords, and structured venue metadata. An optional AI score may rank uncertain candidates but cannot publish them automatically.

### Deduplication

Match records in this order:

1. Exact DOI.
2. Exact arXiv identifier.
3. Exact normalized title.
4. High title similarity with compatible year and authors.

Merged records retain the most authoritative paper URL and all non-conflicting code, project, identifier, and provenance fields.

### Repository and Rendering

`data/papers.yml` is the canonical source of truth. `data/review_queue.yml` holds unresolved candidates. READMEs and reports are generated artifacts.

### Automation

The update CLI runs collection, normalization, verification, classification, deduplication, link checking, persistence, and rendering. GitHub Actions calls the same CLI used locally.

## Canonical Data Model

Each paper contains:

- Stable repository ID.
- Original English title and authors.
- Publication year and canonical venue.
- Publication status.
- Catalog memberships.
- Task and sensor/modality tags.
- Verified paper, code, and project URLs.
- DOI and arXiv identifiers when available.
- Official evidence URL.
- Discovery and verification sources.
- First-seen and last-verified dates.

A versioned JSON Schema validates the YAML files. Required identity, venue, year, status, and evidence fields cannot be empty for a public paper.

## Update Data Flow

1. Load venue, keyword, and runtime configuration.
2. Query enabled collectors for the requested year window.
3. Normalize titles, authors, venues, identifiers, and URLs.
4. Classify event-camera and visual-SNN relevance.
5. Verify publication status using source priority.
6. Deduplicate against candidates and canonical data.
7. Validate paper, code, project, and evidence links.
8. Write accepted or published records to `papers.yml`.
9. Write unresolved records to `review_queue.yml`.
10. Generate English and Chinese READMEs and a monthly report.
11. Validate all generated artifacts before committing.

The pipeline is idempotent: identical inputs produce no second diff.

## Error Handling

- Use explicit timeouts, polite rate limits, exponential backoff, and response caching.
- Record failed sources while allowing healthy sources to continue.
- Never remove verified papers because a source is temporarily unavailable.
- Mark runs with failed required sources as `partial`.
- Quarantine invalid records with a reason.
- Report broken links without automatically deleting papers.
- Replace generated files only after the complete candidate dataset passes validation.
- Never expose credentials in errors or reports.

## Presentation

Both README files contain project purpose, news, statistics, Event Camera Papers, Visual SNN Papers, and contribution instructions.

Years sort descending. Within a year, venue groups follow configured priority and titles sort deterministically.

```markdown
- Paper Title (**CVPR 2026**). [[paper](...)] [[code](...)] [[project](...)] `Detection` `Event+RGB`
```

The Chinese README translates navigation, descriptions, instructions, and labels. Paper titles remain original.

## Repository Layout

```text
.
├── README.md
├── README.zh-CN.md
├── CONTRIBUTING.md
├── CHANGELOG.md
├── LICENSE
├── LICENSE-DATA
├── Makefile
├── pyproject.toml
├── config/
│   ├── venues.yml
│   ├── keywords.yml
│   └── settings.yml
├── data/
│   ├── schema.json
│   ├── papers.yml
│   └── review_queue.yml
├── reports/monthly/
├── src/event_camera_papers/
│   ├── cli.py
│   ├── models.py
│   ├── pipeline.py
│   ├── collectors/
│   ├── classification/
│   ├── deduplication/
│   ├── verification/
│   └── rendering/
├── tests/
│   ├── fixtures/
│   ├── unit/
│   └── integration/
├── docs/superpowers/
│   ├── specs/
│   └── plans/
└── .github/workflows/
    ├── ci.yml
    ├── monthly-update.yml
    └── link-check.yml
```

## Testing and Quality

Development follows red-green-refactor TDD.

Required checks:

- Pytest tests for models, normalization, classification, verification, deduplication, rendering, and failure isolation.
- Fixture-based collector tests without live network dependency.
- A bounded live integration suite.
- Idempotency and deterministic-order tests.
- Ruff formatting and lint checks.
- Strict mypy type checking.
- Pre-commit hooks.
- Schema validation.
- Non-destructive link checks.

## Git and Release Policy

- Bootstrap is committed directly to `main` in small Conventional Commit units.
- Subsequent development uses feature branches and pull requests.
- Monthly branches use `automation/papers-YYYY-MM`.
- Scheduled pull requests use `automated-update` and report source health, additions, duplicates, rejections, unresolved candidates, and broken links.
- Scheduled pull requests are never auto-merged.
- Code uses MIT; curated metadata uses CC BY 4.0.
- `v0.1.0` marks the usable scaffold.
- `v1.0.0` marks the verified 2024–2026 backfill and stable automation.

## Scheduled Workflow

The monthly workflow runs at 09:17 Asia/Shanghai on the first day of each month and supports manual execution. It grants only the permissions required to write contents and create pull requests. Initial sources require no paid credentials. Future credentials must use GitHub Actions secrets.

A monthly pull request is created only when canonical data, documentation, reports, or tracked link status changes.

## Acceptance Criteria

The initial release is complete when:

- Verified 2024–2026 papers are available in both catalog views.
- Every public paper has official acceptance or publication evidence.
- Event-camera and visual-SNN memberships are independent.
- Both READMEs are generated from canonical data.
- Re-running with unchanged fixtures creates no diff.
- Unit, integration, lint, type, schema, and rendering checks pass.
- A manual Actions run creates an update PR when fixture data adds a paper.
- A no-change run creates no meaningless paper-data diff.
- Contributor documentation explains missing-paper submission and evidence evaluation.
