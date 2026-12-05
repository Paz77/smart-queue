"""Wait-time estimates that learn each service's real pace.

A service's expected_duration is what an admin typed in. How long people really
take shows up in the visit history: the time between one person being called and
the next. pace() reads that history, and estimate_wait() turns a pace and a
place in line into minutes.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from itertools import pairwise
from statistics import median

from sqlmodel import Session, col, select

from app.models import Service, Visit

HISTORY_DAYS = 14  # only recent visits, so the pace follows how the desk works now
MIN_GAP_MINUTES = 1  # quicker than this is a double click or a skip, not a real visit
MAX_GAP_MINUTES = 60  # longer than this the desk was idle or closed
MIN_SAMPLES = 5  # fewer gaps than this is too little to trust over the admin's number


@dataclass(frozen=True)
class Pace:
    """Minutes each person takes at a service, and where that number came from."""

    minutes_per_person: int
    basis: str  # "history" (learned from recent visits) or "expected" (the admin's set duration)
    sample_size: int  # gaps the history pace is based on; 0 for "expected"


def pace(session: Session, service: Service, now: datetime | None = None) -> Pace:
    """How many minutes each person really takes at this service.

    Looks at the times people were called over the last HISTORY_DAYS days and
    takes the median gap between one call and the next, skipping gaps that are
    too short to be a visit or so long the desk must have been idle. With fewer
    than MIN_SAMPLES usable gaps it falls back to the service's expected_duration.

    The median, not the mean, so one unusually long visit doesn't move the estimate.
    """
    now = _utc(now or datetime.now(timezone.utc))
    statement = (
        select(Visit.served_at)
        .where(
            Visit.service_id == service.id,
            Visit.outcome == "served",
            col(Visit.served_at) >= now - timedelta(days=HISTORY_DAYS),
            col(Visit.served_at) <= now,
        )
        .order_by(col(Visit.served_at))
    )
    called = [_utc(served_at) for served_at in session.exec(statement).all()]
    gaps = [
        minutes
        for earlier, later in pairwise(called)
        if MIN_GAP_MINUTES <= (minutes := (later - earlier).total_seconds() / 60) <= MAX_GAP_MINUTES
    ]
    if len(gaps) < MIN_SAMPLES:
        return Pace(service.expected_duration, "expected", 0)
    return Pace(max(1, round(median(gaps))), "history", len(gaps))


def estimate_wait(position: int, minutes_per_person: int) -> int:
    """Estimated wait in minutes for someone at this position.

    Place in line times the minutes each person takes: the people ahead plus this
    person's own turn. Someone 3rd in line at 15 minutes a person waits about 45.

    To quote a wait to somebody who has not joined yet, pass the position they
    would take, i.e. the length of the line plus one. A position of 0 or less
    means the person has been called and is no longer waiting, so the wait is 0.
    """
    if position <= 0:
        return 0
    return position * minutes_per_person


def wait_for(session: Session, service: Service, position: int) -> int:
    """estimate_wait at this service's current pace."""
    return estimate_wait(position, pace(session, service).minutes_per_person)


def _utc(moment: datetime) -> datetime:
    """The same moment as an aware UTC datetime. Times are stored in UTC, and
    SQLModel only accepts aware datetimes in queries."""
    if moment.tzinfo is None:
        return moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)
