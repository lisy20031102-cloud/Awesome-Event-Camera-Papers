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
