# Awesome Event Camera Papers Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a tested Python pipeline that curates verified 2024–current event-camera and visual-SNN papers, renders bilingual Awesome lists, and opens a monthly GitHub pull request.

**Architecture:** Source-specific collectors return a common `PaperCandidate` model. Deterministic normalization, classification, verification, and deduplication produce canonical YAML data, from which bilingual README files and run reports are rendered. The same CLI runs locally and in GitHub Actions.

**Tech Stack:** Python 3.12, Pydantic 2, HTTPX, Beautiful Soup 4, PyYAML, RapidFuzz, Typer, Jinja2, pytest, respx, Ruff, mypy, pre-commit, GitHub Actions.

## Global Constraints

- Initial data window is 2024–2026; runtime upper year defaults to the current year.
- Public lists contain only officially verified `accepted` or `published` papers.
- Event-camera and visual-SNN memberships are independent and may overlap.
- Original paper titles remain English in both README files.
- Scheduled updates run on day 1 at 09:17 `Asia/Shanghai` and create, but never merge, a pull request.
- Production code follows red-green-refactor TDD.
- Generated files and YAML ordering are deterministic and idempotent.
- Initial public APIs require no paid credentials.

## File Responsibility Map

- `pyproject.toml`: package metadata, dependencies, tool configuration, CLI entry point.
- `src/event_camera_papers/models.py`: canonical enums and Pydantic models.
- `src/event_camera_papers/config.py`: typed YAML configuration loading.
- `src/event_camera_papers/normalization.py`: title, DOI, arXiv, author, and URL normalization.
- `src/event_camera_papers/classification.py`: deterministic catalog membership and task tagging.
- `src/event_camera_papers/deduplication.py`: candidate identity matching and merge policy.
- `src/event_camera_papers/http.py`: rate-limited, cached, retrying HTTP transport.
- `src/event_camera_papers/collectors/`: source adapters returning `PaperCandidate` values.
- `src/event_camera_papers/verification.py`: publication evidence and source-priority rules.
- `src/event_camera_papers/linkcheck.py`: non-destructive URL status checks.
- `src/event_camera_papers/repository.py`: schema-validated atomic YAML reads and writes.
- `src/event_camera_papers/pipeline.py`: orchestration and run-report creation.
- `src/event_camera_papers/rendering.py`: deterministic bilingual README generation.
- `src/event_camera_papers/cli.py`: `update`, `render`, and `validate` commands.
- `config/`: venue, keyword, and runtime settings.
- `data/`: canonical papers, review queue, and JSON Schema.
- `templates/`: English and Chinese Jinja templates.
- `tests/fixtures/`: stable upstream payloads for offline tests.
- `.github/workflows/`: CI, monthly update, and link-check automation.

---

### Task 1: Package Foundation and Canonical Models

**Files:**
- Create: `pyproject.toml`
- Create: `src/event_camera_papers/__init__.py`
- Create: `src/event_camera_papers/models.py`
- Create: `tests/unit/test_models.py`
- Create: `.gitignore`

**Interfaces:**
- Produces: `PublicationStatus`, `Catalog`, `SourceKind`, `PaperCandidate`, `Paper`, `SourceResult`, and `UpdateReport`.
- Consumers: every later task imports these types; their field names must not change without updating the schema and tests.

- [ ] **Step 1: Add the failing model tests**

```python
from datetime import date

import pytest
from pydantic import ValidationError

from event_camera_papers.models import Catalog, Paper, PublicationStatus


def test_public_paper_requires_official_evidence() -> None:
    with pytest.raises(ValidationError, match="evidence_url"):
        Paper(
            id="cvpr-2025-eventgpt",
            title="EventGPT",
            authors=["A. Author"],
            year=2025,
            venue="CVPR",
            status=PublicationStatus.PUBLISHED,
            catalogs={Catalog.EVENT_CAMERA},
            paper_url="https://example.org/paper",
            first_seen=date(2026, 7, 17),
            last_verified=date(2026, 7, 17),
        )


def test_paper_accepts_overlapping_catalogs() -> None:
    paper = Paper(
        id="neurips-2025-spikefet",
        title="Fully Spiking Neural Networks for Unified Frame-Event Object Tracking",
        authors=["A. Author"],
        year=2025,
        venue="NeurIPS",
        status=PublicationStatus.ACCEPTED,
        catalogs={Catalog.EVENT_CAMERA, Catalog.VISUAL_SNN},
        paper_url="https://openreview.net/forum?id=example",
        evidence_url="https://openreview.net/forum?id=example",
        first_seen=date(2026, 7, 17),
        last_verified=date(2026, 7, 17),
    )
    assert paper.catalogs == {Catalog.EVENT_CAMERA, Catalog.VISUAL_SNN}
```

- [ ] **Step 2: Run the test and verify RED**

Run: `python -m pytest tests/unit/test_models.py -q`  
Expected: collection fails because `event_camera_papers.models` does not exist.

- [ ] **Step 3: Add project configuration**

Create `pyproject.toml` with Python `>=3.12`, runtime dependencies `pydantic`, `httpx`, `beautifulsoup4`, `PyYAML`, `rapidfuzz`, `typer`, `jinja2`, and `tenacity`; add the `event-papers = "event_camera_papers.cli:app"` script. Configure Ruff for line length 100, mypy with `strict = true`, pytest test paths, and coverage failure below 85 percent. Add the corresponding development dependencies in a `dev` optional group.

- [ ] **Step 4: Implement the minimal models**

```python
from datetime import date
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, model_validator


class PublicationStatus(StrEnum):
    ACCEPTED = "accepted"
    PUBLISHED = "published"
    UNVERIFIED = "unverified"


class Catalog(StrEnum):
    EVENT_CAMERA = "event-camera"
    VISUAL_SNN = "visual-snn"


class SourceKind(StrEnum):
    OFFICIAL = "official"
    PUBLISHER = "publisher"
    INDEX = "index"
    PREPRINT = "preprint"


class PaperCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str
    authors: list[str] = Field(default_factory=list)
    year: int = Field(ge=2024)
    venue: str | None = None
    abstract: str | None = None
    paper_url: HttpUrl
    evidence_url: HttpUrl | None = None
    code_url: HttpUrl | None = None
    project_url: HttpUrl | None = None
    doi: str | None = None
    arxiv_id: str | None = None
    source: str
    source_kind: SourceKind
    claimed_status: PublicationStatus = PublicationStatus.UNVERIFIED


class Paper(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    title: str
    authors: list[str]
    year: int = Field(ge=2024)
    venue: str
    status: PublicationStatus
    catalogs: set[Catalog] = Field(min_length=1)
    tasks: set[str] = Field(default_factory=set)
    modalities: set[str] = Field(default_factory=set)
    paper_url: HttpUrl
    evidence_url: HttpUrl | None = None
    code_url: HttpUrl | None = None
    project_url: HttpUrl | None = None
    doi: str | None = None
    arxiv_id: str | None = None
    sources: set[str] = Field(default_factory=set)
    first_seen: date
    last_verified: date

    @model_validator(mode="after")
    def require_evidence(self) -> "Paper":
        if self.status != PublicationStatus.UNVERIFIED and self.evidence_url is None:
            raise ValueError("evidence_url is required for a public paper")
        return self


class SourceResult(BaseModel):
    source: str
    candidates: list[PaperCandidate] = Field(default_factory=list)
    error: str | None = None


class UpdateReport(BaseModel):
    run_date: date
    status: str
    added_ids: list[str] = Field(default_factory=list)
    updated_ids: list[str] = Field(default_factory=list)
    duplicate_count: int = 0
    review_count: int = 0
    source_results: list[SourceResult] = Field(default_factory=list)
    broken_links: dict[str, list[str]] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)
```

- [ ] **Step 5: Verify GREEN and quality tools**

Run: `python -m pytest tests/unit/test_models.py -q`  
Expected: `2 passed`.

Run: `ruff check src tests && ruff format --check src tests && mypy src`  
Expected: all commands exit 0.

- [ ] **Step 6: Commit**

```bash
git add pyproject.toml .gitignore src/event_camera_papers tests/unit/test_models.py
git commit -m "feat: add canonical paper models"
```

### Task 2: Typed Configuration and Normalization

**Files:**
- Create: `config/settings.yml`
- Create: `config/venues.yml`
- Create: `config/keywords.yml`
- Create: `src/event_camera_papers/config.py`
- Create: `src/event_camera_papers/normalization.py`
- Create: `tests/unit/test_config.py`
- Create: `tests/unit/test_normalization.py`

**Interfaces:**
- Produces: `AppConfig`, `VenueConfig`, `KeywordConfig`, `load_config(path)`, `normalize_title`, `normalize_doi`, `normalize_arxiv_id`, and `paper_id`.
- Consumes: enums from Task 1.

- [ ] **Step 1: Write failing tests for config and normalization**

```python
from event_camera_papers.config import load_config
from event_camera_papers.normalization import normalize_arxiv_id, normalize_doi, normalize_title, paper_id


def test_load_config_resolves_auto_end_year(tmp_path) -> None:
    root = tmp_path
    (root / "settings.yml").write_text("start_year: 2024\nend_year: auto\n", encoding="utf-8")
    (root / "venues.yml").write_text("venues: []\n", encoding="utf-8")
    (root / "keywords.yml").write_text("event_camera: []\nvisual_snn: []\nvision: []\nnegative: []\n", encoding="utf-8")
    config = load_config(root, current_year=2026)
    assert config.start_year == 2024
    assert config.end_year == 2026


def test_normalizers_produce_stable_identity() -> None:
    assert normalize_title("  EventGPT:  Event–Stream Understanding ") == "eventgpt event stream understanding"
    assert normalize_doi("https://doi.org/10.1000/ABC") == "10.1000/abc"
    assert normalize_arxiv_id("arXiv:2412.00832v2") == "2412.00832"
    assert paper_id("CVPR", 2025, "EventGPT: Event Stream Understanding") == "cvpr-2025-eventgpt-event-stream-understanding"
```

- [ ] **Step 2: Run tests and verify RED**

Run: `pytest tests/unit/test_config.py tests/unit/test_normalization.py -q`  
Expected: imports fail because both modules are missing.

- [ ] **Step 3: Add exact default configuration**

Set `settings.yml` to start at 2024, use `auto` for the end year, timeout 20 seconds, concurrency 4, three retries, title similarity 96, and cache directory `.cache/http`. In `venues.yml`, define the approved conference and journal names, aliases, family, priority, and enabled collectors. In `keywords.yml`, define event-camera terms (`event camera`, `event-based vision`, `DVS`, `DAVIS`, `ATIS`, `neuromorphic vision`, `spike camera`), SNN terms, vision-task terms, and the approved negative terms.

- [ ] **Step 4: Implement typed configuration and pure normalizers**

Use Pydantic models that reject unknown keys. `load_config` must read all three files, resolve `end_year: auto` from its explicit `current_year` argument, reject `end_year < start_year`, and return an immutable configuration object. Implement Unicode NFKC normalization, punctuation-to-space conversion, DOI URL stripping, arXiv version stripping, and lowercase hyphenated stable IDs.

- [ ] **Step 5: Verify GREEN**

Run: `pytest tests/unit/test_config.py tests/unit/test_normalization.py -q`  
Expected: all tests pass.

- [ ] **Step 6: Commit**

```bash
git add config src/event_camera_papers/config.py src/event_camera_papers/normalization.py tests/unit/test_config.py tests/unit/test_normalization.py
git commit -m "feat: add typed curation configuration"
```

### Task 3: Deterministic Classification and Deduplication

**Files:**
- Create: `src/event_camera_papers/classification.py`
- Create: `src/event_camera_papers/deduplication.py`
- Create: `tests/unit/test_classification.py`
- Create: `tests/unit/test_deduplication.py`

**Interfaces:**
- Produces: `ClassificationResult`, `MergedCandidate`, `classify_candidate(candidate, keywords)`, `same_work(left, right, threshold)`, and `merge_candidates(records)`.
- Consumes: `PaperCandidate`, `Catalog`, keyword configuration, and normalization functions.

- [ ] **Step 1: Write failing behavior tests**

```python
from event_camera_papers.classification import classify_candidate
from event_camera_papers.deduplication import merge_candidates
from event_camera_papers.models import Catalog, PaperCandidate, PublicationStatus, SourceKind


def candidate(title: str, *, doi: str | None = None, source: str = "arxiv") -> PaperCandidate:
    return PaperCandidate(
        title=title,
        year=2025,
        paper_url="https://example.org/paper",
        doi=doi,
        source=source,
        source_kind=SourceKind.PREPRINT,
        claimed_status=PublicationStatus.UNVERIFIED,
    )


def test_event_snn_paper_gets_both_catalogs(keyword_config) -> None:
    result = classify_candidate(
        candidate("Fully Spiking Neural Networks for Unified Frame-Event Object Tracking"),
        keyword_config,
    )
    assert result.catalogs == {Catalog.EVENT_CAMERA, Catalog.VISUAL_SNN}


def test_generic_language_snn_is_excluded(keyword_config) -> None:
    result = classify_candidate(candidate("Spiking Language Models for Text Generation"), keyword_config)
    assert result.catalogs == set()


def test_duplicate_doi_merges_sources() -> None:
    merged = merge_candidates([
        candidate("EventGPT", doi="10.1000/event", source="crossref"),
        candidate("EventGPT: Event Stream Understanding", doi="10.1000/event", source="arxiv"),
    ])
    assert len(merged) == 1
    assert {item.source for item in merged[0].records} == {"crossref", "arxiv"}
```

- [ ] **Step 2: Verify RED**

Run: `pytest tests/unit/test_classification.py tests/unit/test_deduplication.py -q`  
Expected: both implementation modules are missing.

- [ ] **Step 3: Implement classification**

Return catalog memberships, task tags, modality tags, score, and explicit match reasons. Event-camera membership requires a positive event-camera term and no dominant negative context. Visual-SNN membership requires at least one SNN term and one visual task or modality term. Terms are matched case-insensitively against normalized title plus abstract.

- [ ] **Step 4: Implement ordered deduplication**

Use exact DOI, exact arXiv ID, exact normalized title, then RapidFuzz token-set ratio at or above the configured threshold. Fuzzy matches additionally require year difference at most one and either overlapping normalized authors or an empty author list on one side. Merge source records without losing provenance.

- [ ] **Step 5: Verify GREEN and deterministic permutations**

Add a parametrized test that passes the same three duplicates in all six permutations and asserts identical merged output. Run:

`pytest tests/unit/test_classification.py tests/unit/test_deduplication.py -q`

Expected: all tests pass.

- [ ] **Step 6: Commit**

```bash
git add src/event_camera_papers/classification.py src/event_camera_papers/deduplication.py tests/unit/test_classification.py tests/unit/test_deduplication.py
git commit -m "feat: classify and deduplicate paper candidates"
```

### Task 4: HTTP Transport and Collector Contract

**Files:**
- Create: `src/event_camera_papers/http.py`
- Create: `src/event_camera_papers/collectors/__init__.py`
- Create: `src/event_camera_papers/collectors/base.py`
- Create: `tests/unit/test_http.py`
- Create: `tests/unit/test_collector_contract.py`

**Interfaces:**
- Produces: `CachedHttpClient.get_text`, `CachedHttpClient.get_json`, `Collector.collect(years)`, and `CollectorRegistry`.
- Consumers: every source adapter and the pipeline.

- [ ] **Step 1: Write failing retry, cache, and contract tests**

Use `respx` to return HTTP 503 twice and HTTP 200 once; assert exactly three requests and a successful JSON value. Run a second call and assert no new network request because the response cache is used. Add a fake collector and assert the registry returns a `SourceResult` rather than leaking its exception.

- [ ] **Step 2: Verify RED**

Run: `pytest tests/unit/test_http.py tests/unit/test_collector_contract.py -q`  
Expected: missing modules.

- [ ] **Step 3: Implement the transport**

Use an injected `httpx.Client`, SHA-256 URL cache keys, atomic cache writes, an identifying user agent, explicit timeout, and Tenacity retry for 429 and 5xx responses. Cache only successful 200 responses. Never cache authentication headers or error bodies.

- [ ] **Step 4: Implement the collector protocol and registry**

```python
from collections.abc import Iterable
from typing import Protocol

from event_camera_papers.models import PaperCandidate


class Collector(Protocol):
    name: str

    def collect(self, years: range) -> list[PaperCandidate]: ...


class CollectorRegistry:
    def __init__(self, collectors: Iterable[Collector]) -> None:
        self.collectors = tuple(collectors)
```

The registry executes each collector independently and converts exceptions into source errors.

- [ ] **Step 5: Verify GREEN**

Run: `pytest tests/unit/test_http.py tests/unit/test_collector_contract.py -q`  
Expected: all tests pass.

- [ ] **Step 6: Commit**

```bash
git add src/event_camera_papers/http.py src/event_camera_papers/collectors tests/unit/test_http.py tests/unit/test_collector_contract.py
git commit -m "feat: add resilient collector transport"
```

### Task 5: Official Conference Collectors

**Files:**
- Create: `src/event_camera_papers/collectors/openreview.py`
- Create: `src/event_camera_papers/collectors/cvf.py`
- Create: `src/event_camera_papers/collectors/pmlr.py`
- Create: `src/event_camera_papers/collectors/ecva.py`
- Create: `tests/fixtures/openreview_iclr_2026.json`
- Create: `tests/fixtures/cvf_cvpr_2025.html`
- Create: `tests/fixtures/pmlr_icml_2025.html`
- Create: `tests/fixtures/ecva_eccv_2024.html`
- Create: `tests/unit/collectors/test_official_collectors.py`

**Interfaces:**
- Produces: four `Collector` implementations with `SourceKind.OFFICIAL`, official evidence URLs, normalized venue names, and accepted/published claims.
- Consumes: HTTP client, config venue queries, and `PaperCandidate`.

- [ ] **Step 1: Save minimal representative upstream fixtures**

Each fixture must contain one relevant paper, one irrelevant paper, authors, official paper URL, and venue/year metadata. Fixtures are trimmed to the smallest legal structure that reproduces the parser contract.

- [ ] **Step 2: Write failing parser tests**

For each adapter, inject fixture content and assert the relevant paper's exact title, year, venue, evidence URL, and official source kind. Also assert malformed input raises a descriptive `CollectorParseError`; the registry must convert that exception to a `SourceResult.error` rather than returning a partially formed candidate.

- [ ] **Step 3: Verify RED**

Run: `pytest tests/unit/collectors/test_official_collectors.py -q`  
Expected: collector modules are missing.

- [ ] **Step 4: Implement OpenReview v2 with explicit v1 fallback**

Use configured venue IDs and decision fields. Accept only notes whose official decision contains `Accept` or whose official venue ID matches the configured accepted venue. API v1 and v2 response decoding must be separate pure functions tested by fixtures.

- [ ] **Step 5: Implement CVF, PMLR, and ECVA HTML parsers**

Parse only official proceedings pages with Beautiful Soup. Resolve relative URLs with `urljoin`, preserve the original title text, and use the proceedings page or official paper page as evidence. Selectors live in adapter constants and parser failures name the missing structure.

- [ ] **Step 6: Verify GREEN**

Run: `pytest tests/unit/collectors/test_official_collectors.py -q`  
Expected: all adapter tests pass offline.

- [ ] **Step 7: Commit**

```bash
git add src/event_camera_papers/collectors tests/fixtures tests/unit/collectors
git commit -m "feat: collect official conference papers"
```

### Task 6: Journal and Discovery Collectors

**Files:**
- Create: `src/event_camera_papers/collectors/crossref.py`
- Create: `src/event_camera_papers/collectors/openalex.py`
- Create: `src/event_camera_papers/collectors/dblp.py`
- Create: `src/event_camera_papers/collectors/arxiv.py`
- Create: `tests/fixtures/crossref_works.json`
- Create: `tests/fixtures/openalex_works.json`
- Create: `tests/fixtures/dblp_search.json`
- Create: `tests/fixtures/arxiv_feed.xml`
- Create: `tests/unit/collectors/test_discovery_collectors.py`

**Interfaces:**
- Produces: journal candidates with publisher evidence and discovery candidates that remain unverified until verification.
- Consumes: HTTP client and `PaperCandidate`.

- [ ] **Step 1: Write failing fixture-based tests**

Assert Crossref normalizes DOI and container title, OpenAlex extracts DOI and authors, DBLP preserves venue claims without treating them as official proof, and arXiv strips version suffixes and always returns `UNVERIFIED` with `SourceKind.PREPRINT`.

- [ ] **Step 2: Verify RED**

Run: `pytest tests/unit/collectors/test_discovery_collectors.py -q`  
Expected: missing collectors.

- [ ] **Step 3: Implement Crossref and OpenAlex pagination**

Filter publication dates by requested year, use configured journal/container allowlists, request only needed fields, and stop at the API cursor boundary. Set evidence only for Crossref records with a DOI and an allowed publisher container.

- [ ] **Step 4: Implement DBLP and arXiv discovery**

DBLP JSON and arXiv Atom parsing are pure functions. Search queries come from keyword configuration. Both adapters preserve claimed venue metadata but do not promote publication status.

- [ ] **Step 5: Verify GREEN**

Run: `pytest tests/unit/collectors/test_discovery_collectors.py -q`  
Expected: all tests pass.

- [ ] **Step 6: Commit**

```bash
git add src/event_camera_papers/collectors tests/fixtures tests/unit/collectors/test_discovery_collectors.py
git commit -m "feat: add journal and discovery collectors"
```

### Task 7: Verification, Link Checking, and YAML Repository

**Files:**
- Create: `src/event_camera_papers/verification.py`
- Create: `src/event_camera_papers/linkcheck.py`
- Create: `src/event_camera_papers/repository.py`
- Create: `data/schema.json`
- Create: `data/papers.yml`
- Create: `data/review_queue.yml`
- Create: `tests/unit/test_verification.py`
- Create: `tests/unit/test_linkcheck.py`
- Create: `tests/unit/test_repository.py`

**Interfaces:**
- Produces: `verify_group`, `check_links`, `PaperRepository.load`, `PaperRepository.save`, and schema validation.
- Consumes: merged candidates and source-priority configuration.

- [ ] **Step 1: Write failing verification tests**

Cover official evidence outranking arXiv claims, a Crossref DOI in an allowed journal becoming published, an unverified candidate remaining in review, and contradictory year/venue evidence remaining in review with a reason.

- [ ] **Step 2: Write failing repository and link tests**

Assert deterministic YAML ordering, atomic replacement after validation, preservation of the old file when validation fails, HEAD-to-GET fallback, and broken-link reporting without paper deletion.

- [ ] **Step 3: Verify RED**

Run: `pytest tests/unit/test_verification.py tests/unit/test_linkcheck.py tests/unit/test_repository.py -q`  
Expected: missing modules.

- [ ] **Step 4: Implement source-priority verification**

Map `OFFICIAL > PUBLISHER > INDEX > PREPRINT`. Promote a merged work only when official/publisher evidence is present and the venue/year are compatible. Produce either a valid `Paper` or a structured review item containing candidate data and explicit reasons.

- [ ] **Step 5: Implement schema-validated atomic persistence**

Serialize sets as sorted lists, sort papers by descending year then configured venue priority then normalized title, validate against `data/schema.json`, write to a sibling temporary file, and replace only after validation succeeds.

- [ ] **Step 6: Implement non-destructive link checks**

Use HEAD first and bounded GET fallback for 403/405 responses. Record status code, final URL, and check timestamp. Do not mutate or remove the paper.

- [ ] **Step 7: Verify GREEN**

Run: `pytest tests/unit/test_verification.py tests/unit/test_linkcheck.py tests/unit/test_repository.py -q`  
Expected: all tests pass.

- [ ] **Step 8: Commit**

```bash
git add src/event_camera_papers/verification.py src/event_camera_papers/linkcheck.py src/event_camera_papers/repository.py data tests/unit/test_verification.py tests/unit/test_linkcheck.py tests/unit/test_repository.py
git commit -m "feat: verify and persist curated papers"
```

### Task 8: Pipeline and Command-line Interface

**Files:**
- Create: `src/event_camera_papers/pipeline.py`
- Create: `src/event_camera_papers/cli.py`
- Create: `tests/unit/test_pipeline.py`
- Create: `tests/unit/test_cli.py`

**Interfaces:**
- Produces: `UpdatePipeline.run(start_year, end_year, today) -> UpdateReport` and CLI commands `update`, `render`, and `validate`.
- Consumes: every core component from Tasks 1–7.

- [ ] **Step 1: Write a failing end-to-end offline pipeline test**

Inject one healthy fake official collector, one failing collector, and one duplicate preprint. Assert the verified paper is added once, the run is `partial`, the failure is reported, the review queue is deterministic, and a second run produces no file changes.

- [ ] **Step 2: Write failing Typer tests**

Use `CliRunner` to assert `event-papers validate` exits 0 on valid fixtures, `update --from-year 2024 --to-year 2026 --offline` uses fixture collectors, and invalid year order exits 2 with a readable message.

- [ ] **Step 3: Verify RED**

Run: `pytest tests/unit/test_pipeline.py tests/unit/test_cli.py -q`  
Expected: pipeline and CLI modules are missing.

- [ ] **Step 4: Implement dependency-injected orchestration**

Pipeline stages run in the approved order. The pipeline collects all source results, classifies, deduplicates, verifies, link-checks, persists only after validation, and returns a report that distinguishes added, updated, duplicate, review, source-error, and broken-link counts.

- [ ] **Step 5: Implement CLI commands**

`update` accepts explicit years, offline fixture mode, cache refresh, and output root. `render` regenerates documentation without network. `validate` checks configuration, schema, canonical YAML, and generated-file consistency. Exit codes are 0 for success, 1 for partial source failure, and 2 for invalid input/data.

- [ ] **Step 6: Verify GREEN**

Run: `pytest tests/unit/test_pipeline.py tests/unit/test_cli.py -q`  
Expected: all tests pass.

- [ ] **Step 7: Commit**

```bash
git add src/event_camera_papers/pipeline.py src/event_camera_papers/cli.py tests/unit/test_pipeline.py tests/unit/test_cli.py
git commit -m "feat: orchestrate paper update pipeline"
```

### Task 9: Bilingual README Rendering and Contributor Documentation

**Files:**
- Create: `src/event_camera_papers/rendering.py`
- Create: `templates/README.md.j2`
- Create: `templates/README.zh-CN.md.j2`
- Create: `tests/golden/README.md`
- Create: `tests/golden/README.zh-CN.md`
- Create: `tests/unit/test_rendering.py`
- Create: `CONTRIBUTING.md`
- Create: `CHANGELOG.md`
- Create: `LICENSE`
- Create: `LICENSE-DATA`
- Create: `.github/ISSUE_TEMPLATE/missing-paper.yml`
- Create: `README.md`
- Create: `README.zh-CN.md`

**Interfaces:**
- Produces: `render_readmes(papers, report, config) -> dict[Path, str]`.
- Consumes: canonical papers, venue priorities, and monthly report.

- [ ] **Step 1: Write failing golden-file rendering tests**

Use three papers spanning both catalogs, two years, and two venue families. Assert exact golden output, overlap in both indexes, descending years, venue priority, verified code-link display, absence of null links, and original English titles in the Chinese output.

- [ ] **Step 2: Verify RED**

Run: `pytest tests/unit/test_rendering.py -q`  
Expected: renderer is missing.

- [ ] **Step 3: Implement deterministic templates and renderer**

Generate project description, news, statistics, Event Camera Papers, Visual SNN Papers, and contribution sections. Use one entry macro for link formatting and one configured venue-family grouping function. Always end generated files with one newline.

- [ ] **Step 4: Add contributor and license documents**

`CONTRIBUTING.md` describes issue/PR submission, required official evidence, review-queue behavior, local setup, validation commands, and Conventional Commits. Add a structured missing-paper issue form requiring title, venue, year, official evidence URL, paper URL, and catalog selection. Add the full MIT license and CC BY 4.0 notice text. Initialize `CHANGELOG.md` with an unreleased section and the design milestone.

- [ ] **Step 5: Generate and verify READMEs**

Run: `event-papers render && git diff --exit-code -- README.md README.zh-CN.md` after accepting the expected generated files. Run rendering a second time and require no diff.

- [ ] **Step 6: Verify GREEN**

Run: `pytest tests/unit/test_rendering.py -q`  
Expected: all tests pass.

- [ ] **Step 7: Commit**

```bash
git add src/event_camera_papers/rendering.py templates tests/golden tests/unit/test_rendering.py README.md README.zh-CN.md CONTRIBUTING.md CHANGELOG.md LICENSE LICENSE-DATA .github/ISSUE_TEMPLATE/missing-paper.yml
git commit -m "feat: render bilingual awesome lists"
```

### Task 10: CI, Monthly Pull Requests, and Link Automation

**Files:**
- Create: `.github/workflows/ci.yml`
- Create: `.github/workflows/monthly-update.yml`
- Create: `.github/workflows/link-check.yml`
- Create: `.pre-commit-config.yaml`
- Create: `Makefile`
- Create: `tests/unit/test_workflows.py`

**Interfaces:**
- Produces: reproducible CI and a monthly branch/PR workflow.
- Consumes: CLI commands from Task 8.

- [ ] **Step 1: Write failing static workflow tests**

Parse YAML and assert CI runs on pull requests, monthly update has `workflow_dispatch`, schedule day 1 at 09:17 `Asia/Shanghai`, exact `contents: write` and `pull-requests: write` permissions, no auto-merge command, and the update command covers 2024 through `auto`.

- [ ] **Step 2: Verify RED**

Run: `pytest tests/unit/test_workflows.py -q`  
Expected: workflow files are missing.

- [ ] **Step 3: Implement CI**

Checkout, install Python 3.12 and dependencies, then run Ruff, mypy, pytest with coverage, `event-papers validate`, and a generated-file diff check. Set concurrency to cancel superseded runs on the same ref.

- [ ] **Step 4: Implement monthly update workflow**

Use the approved schedule and manual trigger. Run the CLI, stop cleanly when there is no diff, otherwise create `automation/papers-YYYY-MM`, commit with `data: update papers for YYYY-MM`, push, and call `gh pr create` with label `automated-update`. Set `GH_TOKEN` to the repository token. The PR body includes the generated monthly report.

- [ ] **Step 5: Implement link check and local commands**

Run the non-destructive link checker monthly and manually. Add `make install`, `make format`, `make lint`, `make test`, `make validate`, and `make check` targets. Configure pre-commit for Ruff and repository validation.

- [ ] **Step 6: Verify GREEN**

Run: `pytest tests/unit/test_workflows.py -q && make check`  
Expected: all checks pass.

- [ ] **Step 7: Commit**

```bash
git add .github .pre-commit-config.yaml Makefile tests/unit/test_workflows.py
git commit -m "ci: automate quality and monthly paper updates"
```

### Task 11: Verified 2024–2026 Backfill

**Files:**
- Create: `scripts/backfill.py`
- Create: `reports/monthly/2026-07-initial-backfill.md`
- Modify: `data/papers.yml`
- Modify: `data/review_queue.yml`
- Modify: `README.md`
- Modify: `README.zh-CN.md`
- Create: `tests/integration/test_live_sources.py`
- Create: `tests/integration/test_backfill.py`

**Interfaces:**
- Produces: verified initial catalog and provenance report.
- Consumes: complete CLI and configured collectors.

- [ ] **Step 1: Add an integration test for bounded live queries**

Mark it `integration` and require each enabled source to return either at least one candidate for its supported year or an explicit structured source error. Assert no secret is required for default sources.

- [ ] **Step 2: Add a backfill acceptance test**

Assert every canonical paper is in 2024–2026, has at least one catalog, has accepted/published status, has official evidence, has a unique DOI/arXiv/title identity, and appears in each relevant generated index.

- [ ] **Step 3: Verify RED before data collection**

Run: `pytest tests/integration/test_backfill.py -q`  
Expected: failure because the initial canonical dataset is empty.

- [ ] **Step 4: Run source-by-source backfill**

Run collectors independently for 2024, 2025, and 2026. Review every `partial` source report before combining results. Store unresolved candidates in the review queue with an explicit reason. Never promote a paper solely because an arXiv abstract names a venue.

- [ ] **Step 5: Review data-quality report**

The report lists counts by year, venue, catalog, task, source, unresolved reason, duplicate resolution, and broken link. Manually inspect every fuzzy duplicate and every paper promoted from publisher rather than official proceedings evidence.

- [ ] **Step 6: Generate and validate public artifacts**

Run: `event-papers render && event-papers validate && pytest tests/integration/test_backfill.py -q`  
Expected: all commands exit 0.

- [ ] **Step 7: Commit**

```bash
git add scripts/backfill.py data reports/monthly/2026-07-initial-backfill.md README.md README.zh-CN.md tests/integration
git commit -m "data: add verified 2024-2026 paper catalog"
```

### Task 12: Release Verification and Upload Package

**Files:**
- Modify: `CHANGELOG.md`
- Create: `docs/UPLOAD_TO_GITHUB.md`
- Create: `dist/Awesome-Event-Camera-Papers-v0.1.0.zip`

**Interfaces:**
- Produces: a clean, reviewable repository archive and upload instructions.
- Consumes: all previous tasks.

- [ ] **Step 1: Run the full clean verification suite**

Run:

```bash
ruff format --check src tests scripts
ruff check src tests scripts
mypy src
pytest -m "not integration" --cov=event_camera_papers --cov-fail-under=85
event-papers validate
event-papers render
git diff --exit-code
```

Expected: every command exits 0 and the working tree remains clean.

- [ ] **Step 2: Run bounded live verification**

Run: `pytest -m integration tests/integration/test_live_sources.py -q`  
Expected: enabled sources pass or produce only documented transient-source skips; required official sources cannot silently fail.

- [ ] **Step 3: Update release notes**

Move implemented items from Unreleased to `0.1.0 - 2026-07-17`. Record collectors, catalog scope, bilingual rendering, tests, and monthly PR automation.

- [ ] **Step 4: Write exact browser-upload instructions**

Document GitHub `Add file → Upload files`, repository Actions settings (`Read and write permissions` and `Allow GitHub Actions to create and approve pull requests`), the first manual `Monthly Paper Update` run, and expected PR review steps.

- [ ] **Step 5: Build the archive**

Create a ZIP containing repository files but excluding `.git`, `.cache`, virtual environments, coverage output, and Python caches. Verify that the ZIP expands to one top-level `Awesome-Event-Camera-Papers` directory and includes `.github/workflows`.

- [ ] **Step 6: Commit release metadata**

```bash
git add CHANGELOG.md docs/UPLOAD_TO_GITHUB.md
git commit -m "docs: prepare v0.1.0 release"
git tag -a v0.1.0 -m "Awesome Event Camera Papers v0.1.0"
```

- [ ] **Step 7: Final repository checks**

Run: `git status --short && git log --oneline --decorate --max-count=15 && git tag --list`  
Expected: empty status, intentional Conventional Commit history, and tag `v0.1.0`.

## Execution Notes

- Tasks 1–10 build the reusable software and automation.
- Task 11 is a separate evidence-heavy data phase and must not weaken publication verification to increase counts.
- Task 12 packages the repository for browser upload because the active GitHub connection is read-only.
- If an upstream HTML layout changes, first add a failing fixture test that reproduces the new layout, then update only that adapter.
- If any production code is written before its failing test, delete that production change and restart the task's red-green-refactor cycle.
