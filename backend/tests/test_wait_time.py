"""Wait-time estimation: the arithmetic, and the pace learned from recent visits.

Every test here starts with no recent history: the no_demo_history fixture clears the
seed's demo visits, so each test sees only the visits it adds, whatever today's date is.
How the seeded demo history plays out is tested in test_services.py.
"""

from datetime import datetime, timedelta, timezone

import pytest
from sqlmodel import col, select

from app.logic import queue_engine, wait_time
from app.logic.wait_time import MAX_GAP_MINUTES, MIN_SAMPLES, Pace, estimate_wait, pace, wait_for
from app.models import Service, Visit
from app.seed import DEMO_PACE

NOW = datetime(2026, 12, 4, 15, 0, tzinfo=timezone.utc)
NORTHGATE_SERVICES = "/api/organizations/org-northgate/services"


@pytest.fixture(autouse=True)
def no_demo_history(session):
    """Remove the seed's demo visits. Jordan's own visits are months old, so they never count."""
    for visit in session.exec(select(Visit).where(col(Visit.id).startswith("v-demo-"))).all():
        session.delete(visit)
    session.commit()


def test_demo_history_is_cleared(session):
    for service_id in DEMO_PACE:
        assert pace(session, session.get(Service, service_id)).basis == "expected"


def called_at(session, service_id, *minutes, now=NOW, outcome="served"):
    """Record people served at the service, each at that many minutes before now."""
    for offset in minutes:
        served_at = now - timedelta(minutes=offset)
        session.add(
            Visit(
                user_id="u-2",
                service_id=service_id,
                joined_at=served_at - timedelta(minutes=30),
                served_at=served_at if outcome == "served" else None,
                outcome=outcome,
            )
        )
    session.commit()


def every(gap, count, start=0):
    """count call times, gap minutes apart, the last one start minutes ago."""
    return [start + gap * i for i in range(count)]


# --- estimate_wait: place in line times minutes per person


@pytest.mark.parametrize(
    ("position", "minutes", "expected"),
    [
        (1, 15, 15),  # front of the line still waits one slot
        (2, 15, 30),
        (3, 15, 45),
        (5, 20, 100),
        (1, 1, 1),
        (10, 8, 80),
    ],
)
def test_wait_is_position_times_pace(position, minutes, expected):
    assert estimate_wait(position, minutes) == expected


@pytest.mark.parametrize("position", [0, -1, -10])
def test_called_or_invalid_positions_wait_zero(position):
    """Position 0 is someone who has been called, so there is nothing left to wait."""
    assert estimate_wait(position, 15) == 0


def test_wait_grows_by_one_slot_per_place():
    waits = [estimate_wait(position, 12) for position in range(1, 6)]
    assert waits == [12, 24, 36, 48, 60]


def test_returns_a_whole_number_of_minutes():
    result = estimate_wait(3, 15)
    assert isinstance(result, int)
    assert not isinstance(result, bool)


# --- pace: falling back to expected_duration


def test_no_history_uses_the_set_duration(session):
    advising = session.get(Service, "svc-advising")  # 15 min per person
    assert pace(session, advising, NOW) == Pace(15, "expected", 0)


@pytest.mark.parametrize(
    ("service_id", "position", "expected"),
    [
        ("svc-advising", 4, 60),  # 15 min per person
        ("svc-finaid", 2, 40),  # 20
        ("svc-it", 1, 10),  # 10
        ("svc-registrar", 3, 24),  # 8
        ("svc-pharmacy", 5, 25),  # 5
    ],
)
def test_without_history_services_use_their_set_duration(session, service_id, position, expected):
    assert wait_for(session, session.get(Service, service_id), position) == expected


def test_too_few_gaps_uses_the_set_duration(session):
    called_at(session, "svc-advising", *every(11, MIN_SAMPLES))  # one gap short
    assert pace(session, session.get(Service, "svc-advising"), NOW) == Pace(15, "expected", 0)


# --- pace: learning from history


def test_steady_history_sets_the_pace(session):
    called_at(session, "svc-advising", *every(11, MIN_SAMPLES + 1))
    assert pace(session, session.get(Service, "svc-advising"), NOW) == Pace(11, "history", MIN_SAMPLES)


def test_one_slow_visit_does_not_move_the_median(session):
    called_at(session, "svc-advising", 0, 10, 20, 30, 40, 85)  # gaps 10, 10, 10, 10, 45
    assert pace(session, session.get(Service, "svc-advising"), NOW).minutes_per_person == 10


def test_idle_gaps_are_ignored(session):
    """A gap longer than MAX_GAP_MINUTES means the desk was idle, not a slow visit."""
    morning = every(10, 3, start=300)
    afternoon = every(10, 4)  # 300 - 30 = 270 minutes idle between the two
    called_at(session, "svc-advising", *morning, *afternoon)
    assert 300 - 30 > MAX_GAP_MINUTES
    assert pace(session, session.get(Service, "svc-advising"), NOW) == Pace(10, "history", 5)


def test_double_clicks_are_ignored(session):
    """Calls seconds apart are skips or mistakes, not visits that took no time."""
    called_at(session, "svc-advising", *every(12, MIN_SAMPLES + 1), 0.1, 0.2)
    assert pace(session, session.get(Service, "svc-advising"), NOW) == Pace(12, "history", MIN_SAMPLES)


def test_visits_older_than_two_weeks_are_ignored(session):
    two_weeks = 14 * 24 * 60
    called_at(session, "svc-advising", *every(11, MIN_SAMPLES + 1, start=two_weeks + 60))
    assert pace(session, session.get(Service, "svc-advising"), NOW).basis == "expected"


def test_visits_after_now_are_ignored(session):
    called_at(session, "svc-advising", *every(11, MIN_SAMPLES + 1, start=-200))
    assert pace(session, session.get(Service, "svc-advising"), NOW).basis == "expected"


def test_people_who_left_are_ignored(session):
    called_at(session, "svc-advising", *every(11, MIN_SAMPLES + 1), outcome="left")
    assert pace(session, session.get(Service, "svc-advising"), NOW).basis == "expected"


def test_other_services_history_does_not_count(session):
    called_at(session, "svc-finaid", *every(11, MIN_SAMPLES + 1))
    assert pace(session, session.get(Service, "svc-advising"), NOW).basis == "expected"
    assert pace(session, session.get(Service, "svc-finaid"), NOW).minutes_per_person == 11


def test_pace_is_rounded_to_whole_minutes(session):
    called_at(session, "svc-advising", 0, 7.4, 14.8, 22.2, 29.6, 37.0)  # gaps of 7.4
    result = pace(session, session.get(Service, "svc-advising"), NOW)
    assert result.minutes_per_person == 7
    assert isinstance(result.minutes_per_person, int)


def test_a_naive_now_is_read_as_utc(session):
    called_at(session, "svc-advising", *every(11, MIN_SAMPLES + 1))
    naive = NOW.replace(tzinfo=None)
    assert pace(session, session.get(Service, "svc-advising"), naive) == Pace(11, "history", MIN_SAMPLES)


def test_defaults_to_the_current_time(session):
    called_at(session, "svc-advising", *every(11, MIN_SAMPLES + 1), now=datetime.now(timezone.utc))
    assert pace(session, session.get(Service, "svc-advising")).basis == "history"


# --- What the API shows


def test_service_list_shows_the_learned_pace(user_client, session):
    called_at(session, "svc-advising", *every(11, MIN_SAMPLES + 1), now=datetime.now(timezone.utc))

    services = {s["id"]: s for s in user_client.get(NORTHGATE_SERVICES).json()}

    advising, registrar = services["svc-advising"], services["svc-registrar"]
    assert (advising["minutesPerPerson"], advising["paceBasis"], advising["paceSampleSize"]) == (11, "history", 5)
    assert advising["expectedDuration"] == 15  # the admin's number is kept
    assert advising["estimatedWait"] == 6 * 11  # a new joiner would be 6th
    assert (registrar["minutesPerPerson"], registrar["paceBasis"], registrar["paceSampleSize"]) == (8, "expected", 0)


def test_admin_queue_waits_use_the_learned_pace(admin_client, session):
    called_at(session, "svc-advising", *every(11, MIN_SAMPLES + 1), now=datetime.now(timezone.utc))

    queue = admin_client.get("/api/admin/services/svc-advising/queue").json()

    assert [e["estimatedWait"] for e in queue["entries"]] == [11, 22, 33, 44, 55]


def test_quote_for_someone_about_to_join(session):
    """The wait quoted before joining counts the line plus the joiner's own turn."""
    advising = session.get(Service, "svc-advising")
    waiting = len(queue_engine.line(session, "svc-advising"))
    assert wait_for(session, advising, waiting + 1) == (waiting + 1) * 15


def test_closed_service_still_estimates(session):
    """Whether a queue is open is a separate question from how long it would take."""
    career = session.get(Service, "svc-career")  # closed, 25 min
    assert queue_engine.is_open(session, career) is False
    assert wait_time.wait_for(session, career, 2) == 50
