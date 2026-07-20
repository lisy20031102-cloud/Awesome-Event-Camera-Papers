from datetime import datetime, timezone

from pydantic import HttpUrl

from event_camera_papers.linkcheck import LinkResponse, check_links
from event_camera_papers.models import Catalog, Paper, PublicationStatus


class FakeClient:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def request(self, method: str, url: str, **_: object) -> LinkResponse:
        self.calls.append(method)
        if method == "HEAD":
            return LinkResponse(status_code=405, url=url)
        return LinkResponse(status_code=200, url="https://example.org/final")


class OfflineClient:
    def request(self, method: str, url: str, **_: object) -> LinkResponse:
        raise OSError("network unavailable")


def paper() -> Paper:
    return Paper(
        id="cvpr-2025-event-vision",
        title="Event Vision",
        authors=["Ada Lovelace"],
        year=2025,
        venue="CVPR",
        status=PublicationStatus.ACCEPTED,
        catalogs={Catalog.EVENT_CAMERA},
        paper_url=HttpUrl("https://example.org/paper"),
        evidence_url=HttpUrl("https://example.org/evidence"),
        first_seen="2025-01-01",
        last_verified="2025-01-01",
    )


def test_head_falls_back_to_get_for_method_rejection() -> None:
    client = FakeClient()
    reports = check_links(
        paper(),
        client=client,
        checked_at=datetime(2026, 7, 17, tzinfo=timezone.utc),
    )

    assert client.calls == ["HEAD", "GET", "HEAD", "GET"]
    assert all(report.status_code == 200 for report in reports)
    assert all(report.final_url == "https://example.org/final" for report in reports)
    assert all(
        report.checked_at == datetime(2026, 7, 17, tzinfo=timezone.utc) for report in reports
    )


def test_broken_link_is_reported_without_mutating_or_removing_paper() -> None:
    original = paper()
    reports = check_links(original, client=OfflineClient())

    assert len(reports) == 2
    assert all(report.error == "network unavailable" for report in reports)
    assert original == paper()
