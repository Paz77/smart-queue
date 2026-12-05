"""Reports for admins: which visits a report covers.

Every test passes a range inside Aug-Sep 2026, where the only seeded visits are
Jordan's (v-1 to v-15). Newer sample visits fall outside it and can't shift the counts.
"""

from datetime import date

import pytest

from app.errors import ApiError
from app.logic.reports import find_visits

AUG_1 = date(2026, 8, 1)
SEP_1 = date(2026, 9, 1)
SEP_30 = date(2026, 9, 30)


def ids(visits) -> list[str]:
    return [visit.id for visit in visits]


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
