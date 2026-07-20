"""Deterministic paper-candidate identity matching and provenance-preserving merges."""

from collections.abc import Iterable
import json

from pydantic import BaseModel, ConfigDict, Field
from rapidfuzz.fuzz import token_set_ratio

from event_camera_papers.models import PaperCandidate
from event_camera_papers.normalization import normalize_arxiv_id, normalize_doi, normalize_title


class MergedCandidate(BaseModel):
    """One work represented by every source record that identified it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    records: tuple[PaperCandidate, ...] = Field(min_length=1)


def _normalized_authors(candidate: PaperCandidate) -> set[str]:
    return {normalize_title(author) for author in candidate.authors if normalize_title(author)}


def same_work(left: PaperCandidate, right: PaperCandidate, threshold: int) -> bool:
    """Return whether candidates identify the same work using ordered evidence."""

    left_doi = normalize_doi(left.doi) if left.doi else ""
    right_doi = normalize_doi(right.doi) if right.doi else ""
    if left_doi and left_doi == right_doi:
        return True

    left_arxiv_id = normalize_arxiv_id(left.arxiv_id) if left.arxiv_id else ""
    right_arxiv_id = normalize_arxiv_id(right.arxiv_id) if right.arxiv_id else ""
    if left_arxiv_id and left_arxiv_id == right_arxiv_id:
        return True

    left_title = normalize_title(left.title)
    right_title = normalize_title(right.title)
    if left_title and left_title == right_title:
        return True

    if abs(left.year - right.year) > 1:
        return False
    left_authors = _normalized_authors(left)
    right_authors = _normalized_authors(right)
    if left_authors and right_authors and not left_authors.intersection(right_authors):
        return False
    return token_set_ratio(left_title, right_title) >= threshold


def _normalized_url(value: object | None) -> str:
    return "" if value is None else str(value)


def _record_key(candidate: PaperCandidate) -> tuple[str, ...]:
    """Produce a total canonical order covering every serialized candidate field."""

    return (
        normalize_title(candidate.title),
        "\x1f".join(normalize_title(author) for author in candidate.authors),
        str(candidate.year),
        normalize_title(candidate.venue) if candidate.venue else "",
        normalize_title(candidate.abstract) if candidate.abstract else "",
        _normalized_url(candidate.paper_url),
        _normalized_url(candidate.evidence_url),
        _normalized_url(candidate.code_url),
        _normalized_url(candidate.project_url),
        normalize_doi(candidate.doi) if candidate.doi else "",
        normalize_arxiv_id(candidate.arxiv_id) if candidate.arxiv_id else "",
        candidate.source.strip().casefold(),
        candidate.source_kind.value,
        candidate.claimed_status.value,
        json.dumps(
            candidate.model_dump(mode="json"),
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        ),
    )


def merge_candidates(
    records: Iterable[PaperCandidate], threshold: int = 96
) -> list[MergedCandidate]:
    """Merge connected duplicate candidates while retaining every input record.

    Pairwise matching is performed over a canonical order and then reduced to
    connected components, so identical input records always produce identical
    output irrespective of their arrival order.
    """

    ordered_records = sorted(records, key=_record_key)
    parents = list(range(len(ordered_records)))

    def find(index: int) -> int:
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    def union(left: int, right: int) -> None:
        left_root, right_root = find(left), find(right)
        if left_root != right_root:
            parents[right_root] = left_root

    for left_index, left in enumerate(ordered_records):
        for right_index in range(left_index + 1, len(ordered_records)):
            if same_work(left, ordered_records[right_index], threshold):
                union(left_index, right_index)

    groups: dict[int, list[PaperCandidate]] = {}
    for index, record in enumerate(ordered_records):
        groups.setdefault(find(index), []).append(record)
    return [MergedCandidate(records=tuple(group)) for group in groups.values()]
