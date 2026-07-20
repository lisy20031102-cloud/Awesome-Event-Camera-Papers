"""Validated, deterministic, atomic persistence for canonical paper YAML."""

from collections.abc import Iterable, Mapping
import json
import os
from pathlib import Path
import tempfile
from typing import Any, cast

import yaml  # type: ignore[import-untyped]

from event_camera_papers.config import VenueConfig
from event_camera_papers.models import Paper
from event_camera_papers.normalization import normalize_title
from event_camera_papers.normalization import normalize_arxiv_id, normalize_doi
from event_camera_papers.verification import ReviewItem


class SchemaValidationError(ValueError):
    """Raised before replacement when canonical data violates its JSON Schema."""


def _schema_type_matches(value: object, schema_type: str) -> bool:
    types: dict[str, type[object] | tuple[type[object], ...]] = {
        "object": dict,
        "array": list,
        "string": str,
        "integer": int,
        "number": (int, float),
        "boolean": bool,
        "null": type(None),
    }
    expected = types.get(schema_type)
    return (
        expected is not None
        and isinstance(value, expected)
        and not (schema_type in {"integer", "number"} and isinstance(value, bool))
    )


def _validate_schema(value: object, schema: Mapping[str, object], location: str = "$") -> None:
    """Validate the JSON-Schema subset used by our versioned canonical files."""

    raw_one_of = schema.get("oneOf")
    if isinstance(raw_one_of, list):
        valid = 0
        errors: list[str] = []
        for option in raw_one_of:
            if not isinstance(option, dict):
                continue
            try:
                _validate_schema(value, cast(dict[str, object], option), location)
            except SchemaValidationError as error:
                errors.append(str(error))
            else:
                valid += 1
        if valid != 1:
            raise SchemaValidationError(
                f"{location}: expected exactly one schema variant ({'; '.join(errors)})"
            )
        return

    schema_type = schema.get("type")
    if isinstance(schema_type, str) and not _schema_type_matches(value, schema_type):
        raise SchemaValidationError(f"{location}: expected {schema_type}")
    raw_enum = schema.get("enum")
    if isinstance(raw_enum, list) and value not in raw_enum:
        raise SchemaValidationError(f"{location}: value is not in enum")
    minimum = schema.get("minimum")
    if isinstance(minimum, int) and isinstance(value, int) and value < minimum:
        raise SchemaValidationError(f"{location}: must be at least {minimum}")
    min_length = schema.get("minLength")
    if isinstance(min_length, int) and isinstance(value, str) and len(value) < min_length:
        raise SchemaValidationError(f"{location}: string is too short")
    min_items = schema.get("minItems")
    if isinstance(min_items, int) and isinstance(value, list) and len(value) < min_items:
        raise SchemaValidationError(f"{location}: must contain at least {min_items} item(s)")

    if isinstance(value, dict):
        required = schema.get("required", [])
        if isinstance(required, list):
            for key in required:
                if isinstance(key, str) and key not in value:
                    raise SchemaValidationError(f"{location}: missing required key '{key}'")
        properties = schema.get("properties", {})
        if not isinstance(properties, dict):
            properties = {}
        if schema.get("additionalProperties") is False:
            unknown = set(value) - set(properties)
            if unknown:
                raise SchemaValidationError(f"{location}: unexpected keys {sorted(unknown)}")
        for key, child in properties.items():
            if key in value and isinstance(key, str) and isinstance(child, dict):
                _validate_schema(value[key], cast(dict[str, object], child), f"{location}.{key}")
    elif isinstance(value, list):
        items = schema.get("items")
        if isinstance(items, dict):
            for index, item in enumerate(value):
                _validate_schema(item, cast(dict[str, object], items), f"{location}[{index}]")


_SORTED_SET_FIELDS = frozenset({"catalogs", "tasks", "modalities", "sources", "reasons"})


def _canonicalize(value: object, *, field_name: str | None = None) -> object:
    """Turn Pydantic's JSON data into stable YAML-friendly primitives."""

    if isinstance(value, Mapping):
        return {str(key): _canonicalize(item, field_name=str(key)) for key, item in value.items()}
    if isinstance(value, (set, frozenset, tuple)):
        normalized = [_canonicalize(item) for item in value]
        return sorted(
            normalized, key=lambda item: json.dumps(item, sort_keys=True, ensure_ascii=False)
        )
    if isinstance(value, list):
        normalized = [_canonicalize(item) for item in value]
        if field_name in _SORTED_SET_FIELDS:
            return sorted(
                normalized, key=lambda item: json.dumps(item, sort_keys=True, ensure_ascii=False)
            )
        return normalized
    return value


class PaperRepository:
    """Read and atomically write canonical papers and the separate review queue."""

    def __init__(
        self,
        root: Path | str,
        *,
        venues: VenueConfig,
        schema_path: Path | str | None = None,
    ) -> None:
        self.root = Path(root)
        self._venues = venues
        self._schema_path = (
            Path(schema_path)
            if schema_path is not None
            else Path(__file__).resolve().parents[2] / "data" / "schema.json"
        )

    @property
    def papers_path(self) -> Path:
        return self.root / "data" / "papers.yml"

    @property
    def review_queue_path(self) -> Path:
        return self.root / "data" / "review_queue.yml"

    def _schema(self) -> Mapping[str, object]:
        try:
            loaded = json.loads(self._schema_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise SchemaValidationError(f"unable to load schema: {error}") from error
        if not isinstance(loaded, dict):
            raise SchemaValidationError("schema root must be an object")
        return cast(Mapping[str, object], loaded)

    def _validate(self, payload: object) -> None:
        _validate_schema(payload, self._schema())

    def _paper_key(self, paper: Paper) -> tuple[int, int, str, str]:
        priorities = {venue.name: venue.priority for venue in self._venues.venues}
        return (
            -paper.year,
            priorities.get(paper.venue, 10**9),
            normalize_title(paper.title),
            paper.id,
        )

    @staticmethod
    def _review_key(item: ReviewItem) -> tuple[str, str, tuple[str, ...], str]:
        canonical = _canonicalize(item.model_dump(mode="json"))
        final_tie_breaker = json.dumps(
            canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        return (
            normalize_title(item.title),
            item.records[0].source.casefold(),
            tuple(reason.value for reason in item.reasons),
            final_tie_breaker,
        )

    def _atomic_yaml_write(self, path: Path, payload: Mapping[str, object]) -> None:
        self._validate(payload)
        temp_path = self._yaml_temp(path, payload)
        try:
            os.replace(temp_path, path)
        finally:
            if temp_path.exists():
                temp_path.unlink()

    @staticmethod
    def _yaml_temp(path: Path, payload: Mapping[str, object]) -> Path:
        """Serialize and fsync one sibling temporary YAML file."""

        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", delete=False
        ) as temporary:
            temporary_path = Path(temporary.name)
            yaml.safe_dump(
                payload,
                temporary,
                allow_unicode=True,
                sort_keys=False,
                default_flow_style=False,
            )
            temporary.flush()
            os.fsync(temporary.fileno())
        return temporary_path

    @staticmethod
    def _backup_temp(path: Path) -> Path | None:
        """Snapshot an existing target into a fsynced sibling backup file."""

        if not path.exists():
            return None
        with tempfile.NamedTemporaryFile(
            mode="wb", dir=path.parent, prefix=f".{path.name}.backup.", delete=False
        ) as temporary:
            temporary_path = Path(temporary.name)
            temporary.write(path.read_bytes())
            temporary.flush()
            os.fsync(temporary.fileno())
        return temporary_path

    def _papers_payload(self, papers: Iterable[Paper]) -> Mapping[str, object]:
        ordered = sorted(papers, key=self._paper_key)
        self._validate_unique_papers(ordered)
        configured_venues = {venue.name for venue in self._venues.venues}
        invalid_venues = sorted({paper.venue for paper in ordered} - configured_venues)
        if invalid_venues:
            raise SchemaValidationError(f"papers use unconfigured venues: {invalid_venues}")
        return {
            "version": 1,
            "papers": [_canonicalize(paper.model_dump(mode="json")) for paper in ordered],
        }

    @staticmethod
    def _validate_unique_papers(papers: Iterable[Paper]) -> None:
        """Reject ambiguous identities before an atomic write can lose a work."""

        seen_ids: dict[str, int] = {}
        seen_dois: dict[str, int] = {}
        seen_arxiv: dict[str, int] = {}
        for index, paper in enumerate(papers):
            if paper.id in seen_ids:
                raise SchemaValidationError(
                    f"$.papers[{index}].id: duplicate stable id '{paper.id}' "
                    f"(first at $.papers[{seen_ids[paper.id]}].id)"
                )
            seen_ids[paper.id] = index
            if paper.doi:
                doi = normalize_doi(paper.doi)
                if doi in seen_dois:
                    raise SchemaValidationError(
                        f"$.papers[{index}].doi: duplicate DOI '{doi}' "
                        f"(first at $.papers[{seen_dois[doi]}].doi)"
                    )
                seen_dois[doi] = index
            if paper.arxiv_id:
                arxiv_id = normalize_arxiv_id(paper.arxiv_id)
                if arxiv_id in seen_arxiv:
                    raise SchemaValidationError(
                        f"$.papers[{index}].arxiv_id: duplicate arXiv id '{arxiv_id}' "
                        f"(first at $.papers[{seen_arxiv[arxiv_id]}].arxiv_id)"
                    )
                seen_arxiv[arxiv_id] = index

    def _review_payload(self, items: Iterable[ReviewItem]) -> Mapping[str, object]:
        return {
            "version": 1,
            "items": [
                _canonicalize(item.model_dump(mode="json"))
                for item in sorted(items, key=self._review_key)
            ],
        }

    def save(self, papers: Iterable[Paper]) -> None:
        """Validate then atomically replace only the public canonical paper file."""

        self._atomic_yaml_write(self.papers_path, self._papers_payload(papers))

    def save_review_queue(self, items: Iterable[ReviewItem]) -> None:
        """Validate then atomically replace the deterministic human review queue."""

        self._atomic_yaml_write(self.review_queue_path, self._review_payload(items))

    def save_all(self, papers: Iterable[Paper], reviews: Iterable[ReviewItem]) -> None:
        """Replace canonical papers and review queue as one recoverable batch.

        Both payloads are completely serialized and schema-validated before any
        destination is replaced.  Sibling backups allow a failed second replace
        to restore the first file, including the case where either target did
        not exist before this call.
        """

        payloads = {
            self.papers_path: self._papers_payload(papers),
            self.review_queue_path: self._review_payload(reviews),
        }
        for payload in payloads.values():
            self._validate(payload)

        temporary: dict[Path, Path] = {}
        backups: dict[Path, Path | None] = {}
        replaced: list[Path] = []
        try:
            for path, payload in payloads.items():
                temporary[path] = self._yaml_temp(path, payload)
                backups[path] = self._backup_temp(path)
            for path in payloads:
                os.replace(temporary[path], path)
                del temporary[path]
                replaced.append(path)
        except Exception:
            for path in reversed(replaced):
                backup = backups.get(path)
                try:
                    if backup is None:
                        path.unlink(missing_ok=True)
                    else:
                        os.replace(backup, path)
                        backups[path] = None
                except OSError:
                    # The original replacement failure remains the primary error;
                    # cleanup below removes any recovery artifact.
                    pass
            raise
        finally:
            for path in temporary.values():
                path.unlink(missing_ok=True)
            for backup in backups.values():
                if backup is not None:
                    backup.unlink(missing_ok=True)

    def _load_yaml(self, path: Path) -> Mapping[str, object]:
        try:
            loaded: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
        except OSError as error:
            raise SchemaValidationError(f"unable to read canonical data: {error}") from error
        if not isinstance(loaded, dict):
            raise SchemaValidationError(f"canonical data must be a mapping: {path}")
        data = cast(Mapping[str, object], loaded)
        self._validate(data)
        return data

    def load(self) -> list[Paper]:
        """Load validated public papers in their canonical configured order."""

        payload = self._load_yaml(self.papers_path)
        raw_papers = payload.get("papers")
        if not isinstance(raw_papers, list):
            raise SchemaValidationError("papers data has no papers list")
        try:
            papers = [Paper.model_validate(item) for item in raw_papers]
        except ValueError as error:
            raise SchemaValidationError(f"paper data does not satisfy model: {error}") from error
        configured_venues = {venue.name for venue in self._venues.venues}
        invalid_venues = sorted({paper.venue for paper in papers} - configured_venues)
        if invalid_venues:
            raise SchemaValidationError(f"papers use unconfigured venues: {invalid_venues}")
        self._validate_unique_papers(papers)
        return sorted(papers, key=self._paper_key)

    def load_review_queue(self) -> list[ReviewItem]:
        """Load validated unresolved records without promoting them to papers."""

        payload = self._load_yaml(self.review_queue_path)
        raw_items = payload.get("items")
        if not isinstance(raw_items, list):
            raise SchemaValidationError("review queue has no items list")
        try:
            items = [ReviewItem.model_validate(item) for item in raw_items]
        except ValueError as error:
            raise SchemaValidationError(f"review data does not satisfy model: {error}") from error
        return sorted(items, key=self._review_key)
