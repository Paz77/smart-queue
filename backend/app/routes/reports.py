from datetime import date

from fastapi import APIRouter, Depends, Query, Response
from sqlmodel import Session

from app.db import get_session
from app.deps import require_admin
from app.logic import reports
from app.models import User
from app.models.report import Report

router = APIRouter(tags=["reports"])


@router.get("/organizations/{organization_id}/reports", response_model=Report)
def get_report(
    organization_id: str,
    date_from: date | None = Query(default=None, alias="from"),
    date_to: date | None = Query(default=None, alias="to"),
    service_id: str | None = Query(default=None, alias="serviceId"),
    admin: User = Depends(require_admin),
    session: Session = Depends(get_session),
):
    return reports.build_report(session, organization_id, date_from, date_to, service_id)


@router.get("/organizations/{organization_id}/reports/{name}.csv", response_class=Response)
def download_report(
    organization_id: str,
    name: str,
    date_from: date | None = Query(default=None, alias="from"),
    date_to: date | None = Query(default=None, alias="to"),
    service_id: str | None = Query(default=None, alias="serviceId"),
    admin: User = Depends(require_admin),
    session: Session = Depends(get_session),
):
    text = reports.report_csv(session, organization_id, name, date_from, date_to, service_id)
    # attachment makes the browser save the file instead of showing it. name is checked by report_csv.
    return Response(text, media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{name}-report.csv"'})
