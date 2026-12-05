import csv
import io
import math
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone

from sqlmodel import Session, col, select

from app.errors import ApiError
from app.logic import queue_engine, services
from app.models import Service, User, Visit
from app.models.report import Report, ReportSummary, ServiceReportRow, UserReportRow, VisitReportRow

CSV_REPORTS = ("users", "services", "visits")
OUTCOME_LABELS = {"served": "Served", "left": "Left", "removed": "Removed", "no_show": "No show"}


def find_visits(
    session: Session,
    organization_id: str,
    date_from: date | None = None,
    date_to: date | None = None,
    service_id: str | None = None,
) -> list[Visit]:
    """The organization's visits that started within the dates, newest first.

    Both dates are whole UTC days and both are included. Leaving one out removes
    that limit. A service from another organization is a 404, the same as a
    missing one, so admins can't learn what other organizations offer.
    """
    services.get_organization(session, organization_id)
    if date_from and date_to and date_from > date_to:
        raise ApiError(422, "validation_error", "From must be on or before To.", {"from": "Must be on or before To."})

    statement = (
        select(Visit)
        .join(Service, col(Visit.service_id) == col(Service.id))
        .where(Service.organization_id == organization_id)
        .order_by(col(Visit.joined_at).desc())
    )
    if service_id is not None:
        service = services.get_service(session, service_id)
        if service.organization_id != organization_id:
            raise ApiError(404, "not_found", "Service not found.")
        statement = statement.where(Visit.service_id == service_id)
    if date_from is not None:
        statement = statement.where(Visit.joined_at >= datetime.combine(date_from, time.min, timezone.utc))
    if date_to is not None:
        statement = statement.where(Visit.joined_at < datetime.combine(date_to + timedelta(days=1), time.min, timezone.utc))
    return list(session.exec(statement).all())


def build_report(
    session: Session,
    organization_id: str,
    date_from: date | None = None,
    date_to: date | None = None,
    service_id: str | None = None,
) -> Report:
    visits = find_visits(session, organization_id, date_from, date_to, service_id)
    return Report(
        summary=summarize(visits),
        services=service_rows(session, organization_id, visits, service_id),
        users=user_rows(session, visits),
    )


def wait_minutes(visit: Visit) -> int | None:
    """Whole minutes from joining to being served, or None if they weren't served."""
    wait = _wait(visit)
    return None if wait is None else _round_minutes(wait)


def summarize(visits: list[Visit]) -> ReportSummary:
    outcomes = [visit.outcome for visit in visits]
    return ReportSummary(
        visits=len(visits),
        served=outcomes.count("served"),
        left=outcomes.count("left"),
        removed=outcomes.count("removed"),
        no_show=outcomes.count("no_show"),
        average_wait=_average_wait(visits),
    )


def service_rows(
    session: Session, organization_id: str, visits: list[Visit], service_id: str | None = None
) -> list[ServiceReportRow]:
    """One row per service, sorted by name; services with no visits get zeros rather than vanishing.

    isOpen and waitingNow describe the line right now, whatever the dates.
    """
    if service_id is not None:
        chosen = [services.get_service(session, service_id)]
    else:
        chosen = services.list_services(session, organization_id)

    by_service = defaultdict(list)
    for visit in visits:
        by_service[visit.service_id].append(visit)

    rows = []
    for service in chosen:
        own = by_service[service.id]
        rows.append(
            ServiceReportRow(
                service_id=service.id,
                name=service.name,
                is_open=queue_engine.is_open(session, service),
                waiting_now=len(queue_engine.line(session, service.id)),
                visits=len(own),
                served=sum(visit.outcome == "served" for visit in own),
                average_wait=_average_wait(own),
            )
        )
    return rows


def user_rows(session: Session, visits: list[Visit]) -> list[UserReportRow]:
    """One row per visitor with a visit in the list, sorted by name."""
    by_user = defaultdict(list)
    for visit in visits:
        by_user[visit.user_id].append(visit)

    rows = []
    for user_id, own in by_user.items():
        user = session.get(User, user_id)
        rows.append(
            UserReportRow(
                user_id=user.id,
                name=user.profile.full_name,
                email=user.email,
                visits=len(own),
                served=sum(visit.outcome == "served" for visit in own),
                last_visit=max(visit.joined_at for visit in own),
            )
        )
    return sorted(rows, key=lambda row: row.name)


def visit_rows(session: Session, visits: list[Visit]) -> list[VisitReportRow]:
    rows = []
    for visit in visits:
        user = session.get(User, visit.user_id)
        rows.append(
            VisitReportRow(
                visit_id=visit.id,
                user_name=user.profile.full_name,
                email=user.email,
                service_name=session.get(Service, visit.service_id).name,
                outcome=visit.outcome,
                joined_at=visit.joined_at,
                served_at=visit.served_at,
                wait=wait_minutes(visit),
            )
        )
    return rows


def report_csv(
    session: Session,
    organization_id: str,
    name: str,
    date_from: date | None = None,
    date_to: date | None = None,
    service_id: str | None = None,
) -> str:
    """One of CSV_REPORTS as spreadsheet-ready text, with the same filters as build_report."""
    if name not in CSV_REPORTS:
        raise ApiError(404, "not_found", "Report not found.")
    visits = find_visits(session, organization_id, date_from, date_to, service_id)

    if name == "users":
        header = ["Name", "Email", "Visits", "Served", "Last visit (UTC)"]
        rows = [[r.name, r.email, r.visits, r.served, _utc(r.last_visit)] for r in user_rows(session, visits)]
    elif name == "services":
        header = ["Service", "Open", "Waiting now", "Visits", "Served", "Average wait (min)"]
        rows = [
            [r.name, "Yes" if r.is_open else "No", r.waiting_now, r.visits, r.served, r.average_wait]
            for r in service_rows(session, organization_id, visits, service_id)
        ]
    else:
        header = ["Joined (UTC)", "Served (UTC)", "Visitor", "Email", "Service", "Outcome", "Wait (min)"]
        rows = [
            [_utc(r.joined_at), _utc(r.served_at), r.user_name, r.email, r.service_name, OUTCOME_LABELS[r.outcome], r.wait]
            for r in visit_rows(session, visits)
        ]

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(header)
    writer.writerows([_cell(value) for value in row] for row in rows)
    # The byte order mark tells Excel the file is UTF-8, so names like "José" aren't garbled.
    return "\ufeff" + buffer.getvalue()


def _utc(moment: datetime | None) -> str:
    if moment is None:
        return ""
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M")


def _cell(value) -> str:
    if value is None:
        return ""
    text = str(value)
    # Spreadsheets run a cell starting with one of these as a formula; the quote keeps it plain text.
    if isinstance(value, str) and text.startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


def _wait(visit: Visit) -> timedelta | None:
    if visit.outcome != "served" or visit.served_at is None:
        return None
    return visit.served_at - visit.joined_at


def _average_wait(visits: list[Visit]) -> int:
    """Average over served visits only, 0 when there are none."""
    waits = [wait for wait in map(_wait, visits) if wait is not None]
    if not waits:
        return 0
    return _round_minutes(sum(waits, timedelta()) / len(waits))


def _round_minutes(span: timedelta) -> int:
    # Halves round up (13.5 -> 14). Python's round() sends some halves down, which reads as a bug in a report.
    return math.floor(span.total_seconds() / 60 + 0.5)
