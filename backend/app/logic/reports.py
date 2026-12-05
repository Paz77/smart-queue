from datetime import date, datetime, time, timedelta, timezone

from sqlmodel import Session, col, select

from app.errors import ApiError
from app.logic import services
from app.models import Service, Visit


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
