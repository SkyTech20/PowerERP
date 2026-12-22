"""The /api/v1 alias of the existing routes (decision 0041 §11.1, powererp/core/api_version.py): the same handler,
rights and answers; the routes written under /api/v1 answer only there; the PowerWARE services have no alias."""

from __future__ import annotations

import pytest

from powererp.core.api_version import alias_path


def test_alias_path():
    assert alias_path("/api/v1/suppliers") == "/api/suppliers"
    assert alias_path("/api/v1") == "/api"
    assert alias_path("/api/v1x/suppliers") is None
    assert alias_path("/api/suppliers") is None
    assert alias_path("/cgi-bin/x") is None


def test_an_existing_route_answers_the_same_under_api_v1(client):
    old = client.get("/api/customers?size=3")
    new = client.get("/api/v1/customers?size=3")
    assert old.status_code == new.status_code == 200
    assert new.get_json() == old.get_json() and new.get_json()["items"]
    one = client.get("/api/v1/customers/hotel-laurier")
    assert one.status_code == 200 and one.get_json()["cCode"] == "HOTEL-LAURIER"
    assert client.get("/api/v1/customers/NOPE").get_json() == {"error": "not_found"}


def test_a_change_through_the_alias(client):
    body = {"cCode": "V1-CUST", "cName": "Through v1", "lActive": True}
    r = client.post("/api/v1/customers", json=body)
    assert r.status_code == 201, r.get_json()
    assert client.get("/api/customers/V1-CUST").get_json()["cName"] == "Through v1"
    r = client.post(
        "/api/v1/customers", json={"cCode": "V1-X", "cName": ""}
    )  # an empty code takes the next number (0039 2.6)
    assert (r.status_code, r.get_json()["error"]) == (422, "required")  # the same error handler (decision 0042)
    assert client.delete("/api/v1/customers/V1-CUST").status_code == 200


@pytest.mark.parametrize("path", ["/api/platform/modules", "/api/users", "/api/admin/company", "/api/suppliers"])
def test_the_alias_is_guarded_exactly_like_the_route(anon, login, path):
    viewer = login(["sales.customers:view"])
    alias = "/api/v1" + path[len("/api") :]
    for c in (anon, viewer):
        old, new = c.get(path), c.get(alias)
        assert (new.status_code, new.get_json()) == (old.status_code, old.get_json()), (path, c)
    assert anon.get(alias).status_code == 401
    assert viewer.get("/api/v1/platform/modules").status_code == 403  # an operator's route stays one


def test_a_route_written_under_api_v1_is_not_an_alias(client):
    assert client.get("/api/v1/currencies").status_code == 200
    assert client.get("/api/currencies").status_code == 404  # a new route: under /api/v1 only
    r = client.patch("/api/v1/currencies")  # a wrong method on the native route: 405 there, not the alias
    assert r.status_code == 405


def test_the_powerware_services_and_unknown_paths(client):
    assert client.get("/api/v1/cgi-bin/anything").status_code == 404
    assert client.get("/api/v1/no-such-route").get_json() == {"error": "not_found"}
    assert client.get("/api/v1/health").status_code == 200
