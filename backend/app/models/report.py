from datetime import datetime

from pydantic import ConfigDict
from pydantic.alias_generators import to_camel
from sqlmodel import SQLModel

# Response schemas only; reports are built from Visit rows and have no table.
# Every wait is in whole minutes, counted from joined_at to served_at.


class ReportSummary(SQLModel):
    model_config = ConfigDict(alias_generator=to_camel, validate_by_name=True)

    visits: int
    served: int
    left: int
    removed: int
    no_show: int
    average_wait: int  # over served visits only; 0 when nobody was served


class ServiceReportRow(SQLModel):
    model_config = ConfigDict(alias_generator=to_camel, validate_by_name=True)

    service_id: str
    name: str
    is_open: bool
    waiting_now: int  # the live line, not limited by the date filter
    visits: int
    served: int
    average_wait: int


class UserReportRow(SQLModel):
    model_config = ConfigDict(alias_generator=to_camel, validate_by_name=True)

    user_id: str
    name: str
    email: str
    visits: int
    served: int
    last_visit: datetime  # when they last joined a line


class VisitReportRow(SQLModel):
    """One past visit. Only exported as visits.csv."""

    model_config = ConfigDict(alias_generator=to_camel, validate_by_name=True)

    visit_id: str
    user_name: str
    email: str
    service_name: str
    outcome: str
    joined_at: datetime
    served_at: datetime | None
    wait: int | None  # None unless served


class Report(SQLModel):
    model_config = ConfigDict(alias_generator=to_camel, validate_by_name=True)

    summary: ReportSummary
    services: list[ServiceReportRow]
    users: list[UserReportRow]
