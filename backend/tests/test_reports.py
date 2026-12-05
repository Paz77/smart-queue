"""Reports for admins: which visits a report covers and the totals built from them.

Every test passes a range inside Aug-Sep 2026, where the only seeded visits are
Jordan's (v-1 to v-15). Newer sample visits fall outside it and can't shift the counts.
"""

import csv
from datetime import date, datetime, timezone

import pytest

from app.errors import ApiError
from app.logic.reports import (
    build_report,
    find_visits,
    report_csv,
    service_rows,
    summarize,
    user_rows,
    visit_rows,
    wait_minutes,
)
from app.models import User, Visit
from app.seed import local

AUG_1 = date(2026, 8, 1)
SEP_1 = date(2026, 9, 1)
SEP_30 = date(2026, 9, 30)


def ids(visits) -> list[str]:
    return [visit.id for visit in visits]


def csv_rows(text: str) -> list[list[str]]:
    return list(csv.reader(text.removeprefix("\ufeff").splitlines()))


def utc_minute(timestamp: str) -> str:
    """A seed timestamp as the CSV writes it."""
    return local(timestamp).strftime("%Y-%m-%d %H:%M")


# --- find_visits ------------------------------------------------------------


def test_finds_the_organizations_visits_newest_first(session):
    visits = find_visits(session, "org-northgate", AUG_1, SEP_30)
    assert ids(visits) == [f"v-{n}" for n in range(1, 11)]


def test_leaves_out_other_organizations_visits(session):
    visits = find_visits(session, "org-riverside", AUG_1, SEP_30)
    assert ids(visits) == ["v-11", "v-12", "v-13", "v-14", "v-15"]


def test_keeps_only_visits_inside_the_dates(session):
    visits = find_visits(session, "org-northgate", SEP_1, SEP_30)
    assert ids(visits) == [f"v-{n}" for n in range(1, 9)]


def test_the_to_day_counts_in_full(session):
    """v-1 joined in the afternoon of Sept 23, so a one-day range must still reach it."""
    day = date(2026, 9, 23)
    assert ids(find_visits(session, "org-northgate", day, day)) == ["v-1"]


def test_from_day_counts_from_its_start(session):
    visits = find_visits(session, "org-northgate", date(2026, 9, 15), SEP_30)
    assert ids(visits) == ["v-1", "v-2", "v-3", "v-4", "v-5"]


def test_to_day_is_the_last_one_counted(session):
    visits = find_visits(session, "org-northgate", AUG_1, date(2026, 9, 8))
    assert ids(visits) == ["v-7", "v-8", "v-9", "v-10"]


def test_without_dates_every_visit_counts(session):
    """No range at all reaches back to the oldest visit and up to now."""
    visits = find_visits(session, "org-northgate")
    assert {f"v-{n}" for n in range(1, 11)} <= set(ids(visits))


def test_filters_by_service(session):
    visits = find_visits(session, "org-northgate", AUG_1, SEP_30, "svc-advising")
    assert ids(visits) == ["v-4", "v-9"]


def test_service_and_dates_combine(session):
    visits = find_visits(session, "org-northgate", SEP_1, SEP_30, "svc-advising")
    assert ids(visits) == ["v-4"]


def test_a_range_with_no_visits_is_empty(session):
    assert find_visits(session, "org-northgate", date(2026, 7, 1), date(2026, 7, 31)) == []


def test_another_organizations_service_is_not_found(session):
    """Looks the same as a missing service, so admins can't probe other organizations."""
    with pytest.raises(ApiError) as caught:
        find_visits(session, "org-northgate", AUG_1, SEP_30, "svc-lab")
    assert caught.value.status == 404
    assert caught.value.code == "not_found"


def test_an_unknown_service_is_not_found(session):
    with pytest.raises(ApiError) as caught:
        find_visits(session, "org-northgate", AUG_1, SEP_30, "svc-nope")
    assert caught.value.status == 404


def test_an_unknown_organization_is_not_found(session):
    with pytest.raises(ApiError) as caught:
        find_visits(session, "org-nope", AUG_1, SEP_30)
    assert caught.value.status == 404


def test_from_after_to_is_rejected(session):
    with pytest.raises(ApiError) as caught:
        find_visits(session, "org-northgate", SEP_30, SEP_1)
    assert caught.value.status == 422
    assert caught.value.code == "validation_error"
    assert "from" in caught.value.fields


# --- wait_minutes -----------------------------------------------------------


def test_wait_is_the_minutes_from_joining_to_being_served(session):
    assert wait_minutes(session.get(Visit, "v-4")) == 44  # 13:30 to 14:14


@pytest.mark.parametrize("visit_id", ["v-3", "v-5"])  # left, no_show
def test_no_wait_unless_served(session, visit_id):
    assert wait_minutes(session.get(Visit, visit_id)) is None


# --- summarize --------------------------------------------------------------


def test_summary_counts_each_outcome_and_averages_the_wait(session):
    summary = summarize(find_visits(session, "org-northgate", AUG_1, SEP_30))

    assert (summary.visits, summary.served, summary.left, summary.removed, summary.no_show) == (10, 7, 2, 0, 1)
    assert summary.average_wait == 29  # 205 minutes over 7 served visits


def test_summary_for_the_other_organization(session):
    summary = summarize(find_visits(session, "org-riverside", AUG_1, SEP_30))

    assert (summary.visits, summary.served, summary.left, summary.removed, summary.no_show) == (5, 3, 1, 0, 1)
    assert summary.average_wait == 20  # 61 minutes over 3


def test_summary_counts_removed_visits(session):
    session.add(Visit(user_id="u-2", service_id="svc-it", joined_at=datetime(2026, 9, 10, 15, tzinfo=timezone.utc), outcome="removed"))
    session.commit()

    summary = summarize(find_visits(session, "org-northgate", AUG_1, SEP_30))
    assert (summary.visits, summary.removed, summary.served) == (11, 1, 7)


def test_empty_summary_is_all_zeros(session):
    summary = summarize([])
    assert (summary.visits, summary.served, summary.left, summary.removed, summary.no_show, summary.average_wait) == (0, 0, 0, 0, 0, 0)


# --- service_rows -----------------------------------------------------------


def test_one_row_per_service_sorted_by_name(session):
    rows = service_rows(session, "org-northgate", find_visits(session, "org-northgate", AUG_1, SEP_30))

    assert [(r.name, r.visits, r.served, r.average_wait, r.waiting_now, r.is_open) for r in rows] == [
        ("Academic Advising", 2, 2, 41, 5, True),
        ("Career Services", 2, 1, 47, 2, False),
        ("Financial Aid", 2, 1, 37, 2, True),
        ("IT Help Desk", 2, 1, 12, 1, True),
        ("Registrar", 2, 2, 14, 0, True),  # 13.5 rounds up
    ]


def test_picking_a_service_gives_only_its_row(session):
    visits = find_visits(session, "org-northgate", AUG_1, SEP_30, "svc-advising")
    rows = service_rows(session, "org-northgate", visits, "svc-advising")

    assert [(r.service_id, r.visits) for r in rows] == [("svc-advising", 2)]


def test_services_with_no_visits_still_get_a_row(session):
    rows = service_rows(session, "org-northgate", [])

    assert len(rows) == 5
    assert all(r.visits == 0 and r.served == 0 and r.average_wait == 0 for r in rows)


# --- user_rows --------------------------------------------------------------


def test_one_row_per_visitor(session):
    rows = user_rows(session, find_visits(session, "org-northgate", AUG_1, SEP_30))

    assert len(rows) == 1
    jordan = rows[0]
    assert (jordan.user_id, jordan.name, jordan.email) == ("u-1", "Jordan Lee", "jordan@queuesmart.dev")
    assert (jordan.visits, jordan.served) == (10, 7)
    assert jordan.last_visit == local("2026-09-23T14:05:00")


def test_visitors_are_sorted_by_name(session):
    session.add(Visit(user_id="u-2", service_id="svc-it", joined_at=datetime(2026, 9, 10, 15, tzinfo=timezone.utc), outcome="removed"))
    session.commit()

    rows = user_rows(session, find_visits(session, "org-northgate", AUG_1, SEP_30))
    assert [(r.name, r.visits, r.served) for r in rows] == [("Jordan Lee", 10, 7), ("Priya Shah", 1, 0)]


def test_no_visits_means_no_visitors(session):
    assert user_rows(session, []) == []


# --- build_report -----------------------------------------------------------


def test_report_has_all_three_parts(session):
    report = build_report(session, "org-northgate", AUG_1, SEP_30)

    assert report.summary.visits == 10
    assert len(report.services) == 5
    assert [r.name for r in report.users] == ["Jordan Lee"]


def test_report_for_one_service(session):
    report = build_report(session, "org-northgate", SEP_1, SEP_30, "svc-advising")

    assert (report.summary.visits, report.summary.average_wait) == (1, 44)
    assert [r.service_id for r in report.services] == ["svc-advising"]


def test_report_for_an_empty_range(session):
    report = build_report(session, "org-northgate", date(2026, 7, 1), date(2026, 7, 31))

    assert report.summary.visits == 0
    assert len(report.services) == 5
    assert report.users == []


# --- visit_rows -------------------------------------------------------------


def test_one_row_per_visit_with_names_filled_in(session):
    rows = visit_rows(session, find_visits(session, "org-northgate", AUG_1, SEP_30))

    assert [row.visit_id for row in rows] == [f"v-{n}" for n in range(1, 11)]
    first = rows[0]
    assert (first.user_name, first.email, first.service_name, first.outcome, first.wait) == (
        "Jordan Lee",
        "jordan@queuesmart.dev",
        "Registrar",
        "served",
        16,
    )


def test_visit_row_has_no_wait_unless_served(session):
    row = visit_rows(session, [session.get(Visit, "v-3")])[0]  # left
    assert (row.served_at, row.wait) == (None, None)


# --- report_csv -------------------------------------------------------------


def test_users_csv(session):
    rows = csv_rows(report_csv(session, "org-northgate", "users", AUG_1, SEP_30))

    assert rows == [
        ["Name", "Email", "Visits", "Served", "Last visit (UTC)"],
        ["Jordan Lee", "jordan@queuesmart.dev", "10", "7", utc_minute("2026-09-23T14:05:00")],
    ]


def test_services_csv(session):
    rows = csv_rows(report_csv(session, "org-northgate", "services", AUG_1, SEP_30))

    assert rows[0] == ["Service", "Open", "Waiting now", "Visits", "Served", "Average wait (min)"]
    assert rows[1] == ["Academic Advising", "Yes", "5", "2", "2", "41"]
    assert rows[2] == ["Career Services", "No", "2", "2", "1", "47"]
    assert len(rows) == 6


def test_visits_csv(session):
    rows = csv_rows(report_csv(session, "org-northgate", "visits", AUG_1, SEP_30))

    assert rows[0] == ["Joined (UTC)", "Served (UTC)", "Visitor", "Email", "Service", "Outcome", "Wait (min)"]
    assert rows[1] == [
        utc_minute("2026-09-23T14:05:00"),
        utc_minute("2026-09-23T14:21:00"),
        "Jordan Lee",
        "jordan@queuesmart.dev",
        "Registrar",
        "Served",
        "16",
    ]
    assert rows[3][1:] == ["", "Jordan Lee", "jordan@queuesmart.dev", "Financial Aid", "Left", ""]  # v-3
    assert len(rows) == 11


def test_outcomes_are_written_for_people(session):
    rows = csv_rows(report_csv(session, "org-northgate", "visits", AUG_1, SEP_30))
    assert {row[5] for row in rows[1:]} == {"Served", "Left", "No show"}


def test_csv_follows_the_filters(session):
    rows = csv_rows(report_csv(session, "org-northgate", "visits", SEP_1, SEP_30, "svc-advising"))
    assert len(rows) == 2  # header and v-4


def test_csv_starts_with_a_byte_order_mark_for_excel(session):
    assert report_csv(session, "org-northgate", "users", AUG_1, SEP_30).startswith("\ufeff")


@pytest.mark.parametrize("name", ["=HYPERLINK(\"x\")", "+1", "-1", "@SUM(1)"])
def test_cells_that_look_like_formulas_are_written_as_text(session, name):
    session.get(User, "u-1").profile.full_name = name
    session.commit()

    rows = csv_rows(report_csv(session, "org-northgate", "users", AUG_1, SEP_30))
    assert rows[1][0] == "'" + name


def test_an_unknown_report_is_not_found(session):
    with pytest.raises(ApiError) as caught:
        report_csv(session, "org-northgate", "secrets", AUG_1, SEP_30)
    assert caught.value.status == 404
