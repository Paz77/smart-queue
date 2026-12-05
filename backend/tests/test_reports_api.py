"""The admin report endpoints, tested over HTTP.

Ranges stay inside Aug-Sep 2026, where the only seeded visits are Jordan's.
"""

import csv

import pytest

NORTHGATE = "/api/organizations/org-northgate/reports"
RIVERSIDE = "/api/organizations/org-riverside/reports"
AUG_SEP = {"from": "2026-08-01", "to": "2026-09-30"}


def csv_rows(response) -> list[list[str]]:
    return list(csv.reader(response.content.decode("utf-8-sig").splitlines()))


def assert_error(response, status, code, field=None):
    assert response.status_code == status, response.text
    error = response.json()["error"]
    assert error["code"] == code
    assert error["message"].strip()
    if field is not None:
        assert error["fields"][field].strip()


def test_admin_gets_the_report(admin_client):
    response = admin_client.get(NORTHGATE, params=AUG_SEP)

    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"summary", "services", "users"}
    assert body["summary"] == {"visits": 10, "served": 7, "left": 2, "removed": 0, "noShow": 1, "averageWait": 29}
    assert len(body["services"]) == 5
    assert set(body["services"][0]) == {"serviceId", "name", "isOpen", "waitingNow", "visits", "served", "averageWait"}
    assert set(body["users"][0]) == {"userId", "name", "email", "visits", "served", "lastVisit"}


def test_filters_come_from_the_address(admin_client):
    params = {"from": "2026-09-01", "to": "2026-09-30", "serviceId": "svc-advising"}
    body = admin_client.get(NORTHGATE, params=params).json()

    assert body["summary"]["visits"] == 1
    assert [row["serviceId"] for row in body["services"]] == ["svc-advising"]


def test_filters_are_optional(admin_client):
    response = admin_client.get(NORTHGATE)

    assert response.status_code == 200, response.text
    assert len(response.json()["services"]) == 5


def test_a_range_with_no_visits_gives_zeros(admin_client):
    body = admin_client.get(NORTHGATE, params={"from": "2026-07-01", "to": "2026-07-31"}).json()

    assert body["summary"]["visits"] == 0
    assert body["summary"]["averageWait"] == 0
    assert body["users"] == []


def test_from_after_to_is_rejected(admin_client):
    response = admin_client.get(NORTHGATE, params={"from": "2026-09-30", "to": "2026-09-01"})
    assert_error(response, 422, "validation_error", "from")


def test_a_badly_written_date_is_rejected(admin_client):
    response = admin_client.get(NORTHGATE, params={"from": "2026-13-01"})
    assert_error(response, 422, "validation_error", "from")


def test_another_organizations_service_is_not_found(admin_client):
    response = admin_client.get(NORTHGATE, params={"serviceId": "svc-lab"})
    assert_error(response, 404, "not_found")


def test_each_admin_gets_their_own_organization(login_as):
    body = login_as("a-2").get(RIVERSIDE, params=AUG_SEP).json()
    assert body["summary"]["visits"] == 5


def test_another_organizations_admin_is_refused(login_as):
    assert_error(login_as("a-2").get(NORTHGATE), 403, "forbidden")


def test_a_visitor_is_refused(user_client):
    assert_error(user_client.get(NORTHGATE), 403, "forbidden")


def test_logged_out_is_refused(client):
    assert_error(client.get(NORTHGATE), 401, "unauthorized")


# --- CSV downloads ----------------------------------------------------------


@pytest.mark.parametrize("name, rows", [("users", 1), ("services", 5), ("visits", 10)])
def test_admin_downloads_each_csv(admin_client, name, rows):
    response = admin_client.get(f"{NORTHGATE}/{name}.csv", params=AUG_SEP)

    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/csv")
    assert response.headers["content-disposition"] == f'attachment; filename="{name}-report.csv"'
    assert len(csv_rows(response)) == rows + 1  # plus the header


def test_csv_follows_the_filters(admin_client):
    params = {"from": "2026-09-01", "to": "2026-09-30", "serviceId": "svc-advising"}
    response = admin_client.get(f"{NORTHGATE}/visits.csv", params=params)
    assert len(csv_rows(response)) == 2


def test_an_unknown_csv_is_not_found(admin_client):
    assert_error(admin_client.get(f"{NORTHGATE}/secrets.csv"), 404, "not_found")


def test_csv_from_after_to_is_rejected(admin_client):
    response = admin_client.get(f"{NORTHGATE}/users.csv", params={"from": "2026-09-30", "to": "2026-09-01"})
    assert_error(response, 422, "validation_error", "from")


def test_csv_another_organizations_admin_is_refused(login_as):
    assert_error(login_as("a-2").get(f"{NORTHGATE}/users.csv"), 403, "forbidden")


def test_csv_a_visitor_is_refused(user_client):
    assert_error(user_client.get(f"{NORTHGATE}/users.csv"), 403, "forbidden")


def test_csv_logged_out_is_refused(client):
    assert_error(client.get(f"{NORTHGATE}/users.csv"), 401, "unauthorized")
