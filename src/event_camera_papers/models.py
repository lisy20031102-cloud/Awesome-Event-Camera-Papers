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
