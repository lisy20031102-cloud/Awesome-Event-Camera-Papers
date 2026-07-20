from pathlib import Path

import yaml

from event_camera_papers.classification import classify_candidate
from event_camera_papers.config import KeywordConfig, load_config
from event_camera_papers.models import Catalog, PaperCandidate, PublicationStatus, SourceKind
from pydantic import HttpUrl


def candidate(title: str, *, abstract: str | None = None) -> PaperCandidate:
    return PaperCandidate(
        title=title,
        abstract=abstract,
        year=2025,
        paper_url=HttpUrl("https://example.org/paper"),
        source="arxiv",
        source_kind=SourceKind.PREPRINT,
        claimed_status=PublicationStatus.UNVERIFIED,
    )


def test_event_snn_paper_gets_both_catalogs() -> None:
    keywords = KeywordConfig(
        event_camera=("event camera", "frame-event", "event-based vision"),
        visual_snn=("spiking neural network", "snn"),
        vision=("object tracking", "visual", "image"),
        negative=("language", "text"),
    )

    result = classify_candidate(
        candidate("Fully Spiking Neural Networks for Unified Frame-Event Object Tracking"),
        keywords,
    )

    assert result.catalogs == {Catalog.EVENT_CAMERA, Catalog.VISUAL_SNN}
    assert result.tasks == {"object tracking"}
    assert result.modalities == {"event camera"}
    assert result.score == 2
    assert result.reasons == {
        Catalog.EVENT_CAMERA: ("event_camera:frame event",),
        Catalog.VISUAL_SNN: ("visual_snn:spiking neural network", "vision:object tracking"),
    }


def test_generic_language_snn_is_excluded() -> None:
    keywords = KeywordConfig(
        event_camera=("event camera",),
        visual_snn=("spiking neural network",),
        vision=("visual", "image"),
        negative=("language", "text"),
    )

    result = classify_candidate(candidate("Spiking Neural Networks for Language Models"), keywords)

    assert result.catalogs == set()
    assert result.score == 0
    assert result.reasons == {}


def test_negative_context_blocks_event_camera_membership_but_not_visual_snn() -> None:
    keywords = KeywordConfig(
        event_camera=("event camera",),
        visual_snn=("spiking neural network",),
        vision=("image",),
        negative=("language",),
    )

    result = classify_candidate(
        candidate("Spiking Neural Network", abstract="Event camera image language translation"),
        keywords,
    )

    assert result.catalogs == {Catalog.VISUAL_SNN}
    assert result.tasks == set()
    assert result.modalities == {"image"}
    assert result.reasons == {
        Catalog.EVENT_CAMERA: ("event_camera:event camera", "negative:language:dominant"),
        Catalog.VISUAL_SNN: ("visual_snn:spiking neural network", "vision:image"),
    }


def test_event_camera_aliases_are_declared_in_keyword_configuration() -> None:
    keywords = load_config(Path(__file__).parents[2] / "config", current_year=2026).keywords

    assert "frame-event" in keywords.event_camera
    assert "event-based vision" in keywords.event_camera


def test_unconfigured_event_stream_language_title_is_not_event_camera() -> None:
    keywords = KeywordConfig(
        event_camera=("event camera", "frame-event", "event-based"),
        visual_snn=("spiking neural network",),
        vision=("image",),
        negative=("language", "text"),
    )

    result = classify_candidate(candidate("Event Stream Encoding for Control Signals"), keywords)

    assert result.catalogs == set()
    assert result.reasons == {}


def test_default_keywords_exclude_event_based_language_modeling() -> None:
    keywords = load_config(Path(__file__).parents[2] / "config", current_year=2026).keywords

    result = classify_candidate(candidate("Event-Based Language Modeling"), keywords)

    assert Catalog.EVENT_CAMERA not in result.catalogs


def test_title_event_camera_match_outweighs_language_context() -> None:
    keywords = KeywordConfig(
        event_camera=("event camera",),
        visual_snn=("spiking neural network",),
        vision=("object tracking",),
        negative=("language",),
    )

    result = classify_candidate(candidate("Language-Guided Event-Camera Object Tracking"), keywords)

    assert result.catalogs == {Catalog.EVENT_CAMERA}
    assert result.reasons == {
        Catalog.EVENT_CAMERA: ("event_camera:event camera", "negative:language:non_dominant")
    }


def test_negative_title_blocks_event_alias_found_only_in_abstract() -> None:
    keywords = KeywordConfig(
        event_camera=("event camera", "event-based"),
        visual_snn=("spiking neural network",),
        vision=("image",),
        negative=("language", "text"),
    )

    result = classify_candidate(
        candidate(
            "Language Models for Discrete Event Forecasting",
            abstract="We use event-based token encodings for text prediction.",
        ),
        keywords,
    )

    assert result.catalogs == set()
    assert result.reasons == {
        Catalog.EVENT_CAMERA: (
            "event_camera:event based",
            "negative:language:dominant",
            "negative:text:dominant",
        )
    }


def test_title_only_classifier_reproduces_the_reviewed_cvf_audit() -> None:
    root = Path(__file__).parents[2]
    keywords = load_config(root / "config", current_year=2026).keywords
    audit = yaml.safe_load((root / "data" / "backfill" / "cvf-audit.yml").read_text())
    assert isinstance(audit, dict)
    entries = audit["entries"]
    assert len(entries) == 45
    for entry in entries:
        classified = classify_candidate(
            PaperCandidate(
                title=entry["title"],
                year=entry["year"],
                venue="CVPR",
                paper_url=entry["official_url"],
                source="cvf",
                source_kind=SourceKind.OFFICIAL,
                claimed_status=PublicationStatus.PUBLISHED,
            ),
            keywords,
        )
        expected = {Catalog(value) for value in entry["catalogs"]}
        assert classified.catalogs == expected, (
            f"audit membership mismatch for {entry['title']!r}: "
            f"expected={expected}, got={classified.catalogs}, reasons={classified.reasons}"
        )


def test_configured_visual_snn_title_override_requires_exact_title_and_visual_context() -> None:
    keywords = KeywordConfig(
        visual_snn_title_overrides=(
            "EventGait: Towards Robust Gait Recognition with Event Streams",
        ),
        vision=("recognition",),
    )

    exact = classify_candidate(
        candidate(
            "EventGait: Towards Robust Gait Recognition with Event Streams",
            abstract=None,
        ).model_copy(update={"venue": "CVPR"}),
        keywords,
    )
    similar = classify_candidate(
        candidate(
            "EventGait: Towards Robust Gait Recognition with Event Stream",
            abstract=None,
        ).model_copy(update={"venue": "CVPR"}),
        keywords,
    )
    non_visual = classify_candidate(
        candidate("EventGait: Towards Robust Gait Recognition with Event Streams"),
        keywords,
    )

    assert Catalog.VISUAL_SNN in exact.catalogs
    assert Catalog.VISUAL_SNN not in similar.catalogs
    assert Catalog.VISUAL_SNN not in non_visual.catalogs
