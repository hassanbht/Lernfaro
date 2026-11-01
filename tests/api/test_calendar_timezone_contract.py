"""Calendar timezone contract: real IANA data, DST and safe refusals.

Phase 4.16.6 recorded a 500 on ``GET /api/calendar/events?tz=Europe/Berlin`` on
Windows and suggested the IANA database might be missing. Phase 4.16.7 re-checked
that: ``tzdata`` is installed, the zone resolves, and the same request answers
200 through the same Next rewrite against a real session. The only reproducible
500 was the rewrite reporting an *unreachable backend* (see
``docs-for-user/PHASE_4_16_7_LEARNING_JOURNEY_AND_WINDOWS_RELIABILITY.md``).

These tests pin what the calendar itself must guarantee, so the original finding
can be reopened on evidence rather than on a hypothesis: every supported zone is
accepted, an unknown zone is refused as a plain 400 that leaks nothing, and a
recurring timed event keeps its wall clock across a DST boundary.
"""

from __future__ import annotations

from datetime import timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from deeptutor.api.routers import calendar as calendar_router
from deeptutor.services.calendar.recurrence import (
    Timing,
    expand,
    format_instant,
    from_wall,
    parse_instant,
    to_wall,
    zone,
)
from deeptutor.services.calendar.store import CalendarStore

#: The exact query the browser sent when the 500 was recorded.
PHASE_4_16_6_QUERY = {
    "start": "2026-10-31T13:01:14.794Z",
    "end": "2026-11-30T13:01:14.794Z",
    "tz": "Europe/Berlin",
    "dt_workspace": "",
}


@pytest.fixture
def client(tmp_path, monkeypatch) -> TestClient:
    store = CalendarStore(tmp_path / "state" / "calendar" / "calendar.sqlite")
    monkeypatch.setattr(calendar_router, "get_calendar_store", lambda: store)
    app = FastAPI()
    app.include_router(calendar_router.router, prefix="/api/calendar")
    return TestClient(app, raise_server_exceptions=False)


# ---------------------------------------------------------------------------
# The zones the product claims to support
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("tzid", ["UTC", "Europe/Berlin", "Europe/Vienna"])
def test_supported_zones_answer_an_occurrence_list(client: TestClient, tzid: str) -> None:
    response = client.get(
        "/api/calendar/events",
        params={
            "start": PHASE_4_16_6_QUERY["start"],
            "end": PHASE_4_16_6_QUERY["end"],
            "tz": tzid,
        },
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"occurrences": [], "revision": 0}


def test_the_phase_4_16_6_request_shape_is_not_a_server_error(client: TestClient) -> None:
    """The recorded failure, replayed verbatim.

    This is a regression guard, not a fix: it fails if the request ever stops
    being a 200 here, which is the only evidence that would justify revisiting
    the Phase 4.16.6 finding.
    """

    response = client.get("/api/calendar/events", params=PHASE_4_16_6_QUERY)
    assert response.status_code == 200, response.text
    assert response.json()["occurrences"] == []


def test_an_unknown_zone_is_a_safe_400(client: TestClient) -> None:
    response = client.get(
        "/api/calendar/events",
        params={
            "start": PHASE_4_16_6_QUERY["start"],
            "end": PHASE_4_16_6_QUERY["end"],
            "tz": "Not/AZone",
        },
    )
    assert response.status_code == 400
    detail = response.json()["detail"]
    assert detail == "Unknown time zone 'Not/AZone'."
    body = response.text
    for leaked in ("Traceback", "zoneinfo", "site-packages", "tzdata"):
        assert leaked not in body


@pytest.mark.parametrize(
    "start,end",
    [
        ("2026-03-01T00:00:00Z", "2026-03-01T00:00:00Z"),  # empty range
        ("2026-01-01T00:00:00Z", "2027-06-01T00:00:00Z"),  # beyond 400 days
        ("2026-03-01", "2026-03-02"),  # not an instant
        ("2026-03-01T00:00:00", "2026-03-02T00:00:00"),  # no offset
    ],
)
def test_invalid_ranges_are_refused_without_internals(
    client: TestClient, start: str, end: str
) -> None:
    response = client.get("/api/calendar/events", params={"start": start, "end": end, "tz": "UTC"})
    assert response.status_code == 400
    assert "Traceback" not in response.text


# ---------------------------------------------------------------------------
# DST: a wall clock, not an offset
# ---------------------------------------------------------------------------


def test_a_daily_event_keeps_its_wall_clock_across_spring_forward() -> None:
    """Europe/Berlin springs forward on 2026-03-29; 09:00 stays 09:00."""

    timing = Timing(
        all_day=False,
        dtstart="2026-03-27T09:00:00",
        dtend="2026-03-27T10:00:00",
        tzid="Europe/Berlin",
        rrule="FREQ=DAILY;COUNT=4",
    )
    berlin = zone("Europe/Berlin")
    instances = expand(
        timing,
        parse_instant("2026-03-27T00:00:00Z"),
        parse_instant("2026-04-02T00:00:00Z"),
        berlin,
    )
    assert len(instances) == 4
    local_hours = {instance.start_at.astimezone(berlin).hour for instance in instances}
    assert local_hours == {9}
    offsets = {instance.start_at.astimezone(berlin).utcoffset() for instance in instances}
    # Before and after the transition: +01:00 then +02:00, never flattened to UTC.
    assert len(offsets) == 2
    assert instances[0].start_at == parse_instant("2026-03-27T08:00:00Z")
    assert instances[-1].start_at == parse_instant("2026-03-30T07:00:00Z")


def test_an_ambiguous_wall_time_round_trips_with_both_folds() -> None:
    """The repeated 02:30 on 2026-10-25 exists twice; both are addressable."""

    wall = "2026-10-25T02:30:00"
    first = from_wall(wall, "Europe/Berlin", fold=0)
    second = from_wall(wall, "Europe/Berlin", fold=1)
    assert second - first == __import__("datetime").timedelta(hours=1)
    assert to_wall(first, "Europe/Berlin") == wall
    assert to_wall(second, "Europe/Berlin") == wall


# ---------------------------------------------------------------------------
# Serialization
# ---------------------------------------------------------------------------


def test_instants_are_normalized_to_utc_seconds() -> None:
    assert format_instant(parse_instant("2026-03-29T11:30:00+02:00")) == "2026-03-29T09:30:00Z"
    assert format_instant(parse_instant("2026-03-29T09:30:00.987Z")) == "2026-03-29T09:30:00Z"
    round_trip = parse_instant(format_instant(parse_instant("2026-10-25T00:30:00Z")))
    assert round_trip.tzinfo == timezone.utc


def test_zone_rejects_a_value_that_is_not_a_zone() -> None:
    with pytest.raises(ValueError) as error:
        zone("../../etc/passwd")
    assert "Unknown time zone" in str(error.value)
