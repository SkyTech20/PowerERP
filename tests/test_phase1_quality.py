"""Several nonconformances on one lot (docs/decisions/0049): the lot stays on hold until the last open one that asks for
it is closed, and the most restrictive decision wins."""

import pytest
from test_crm_concurrency import _sessions, contend
from test_quality import NC, _lot, _nc, _status, bread  # noqa: F401 (bread: a fixture)

pytestmark = pytest.mark.usefixtures("bread")


def opened(client, **over):
    r = _nc(client, **{"lHoldLot": True, **over})
    assert r.status_code == 201, r.get_json()
    return r.get_json()["iNo"]


def close(client, no, disposition):
    r = client.post(f"{NC}/{no}/close", json={"cDisposition": disposition, "cAction": "done"})
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def lot(client):
    b1 = _lot(client, "B1")
    return b1["cStatus"], b1["iNC"]


@pytest.mark.parametrize("first, last", [(0, 1), (1, 0)])
def test_the_lot_is_released_by_the_last_nonconformance_closed(client, first, last):
    nos = [opened(client), opened(client)]
    closed = close(client, nos[first], "use_as_is")
    assert (closed["cLotStatus"], lot(client)) == ("on_hold", ("on_hold", nos[last]))
    assert close(client, nos[last], "use_as_is")["cLotStatus"] == "released"


def test_one_that_does_not_ask_for_the_hold_does_not_keep_it(client):
    a = opened(client)
    opened(client, lHoldLot=False)
    assert close(client, a, "use_as_is")["cLotStatus"] == "released"


def test_a_lot_rejected_by_one_is_not_released_by_the_other(client):
    a, b = opened(client), opened(client)
    assert close(client, b, "scrap")["cLotStatus"] == "rejected"
    assert close(client, a, "use_as_is")["cLotStatus"] == "rejected"


def test_two_rejections_need_two_changes_of_mind(client):
    a, b = opened(client), opened(client)
    close(client, a, "scrap")
    close(client, b, "return_supplier")
    assert client.post(f"{NC}/{a}/reopen", json={"cComment": "second look"}).status_code == 200
    assert close(client, a, "use_as_is")["cLotStatus"] == "rejected"


def test_a_lot_to_rework_is_not_released_by_the_other(client):
    a, b = opened(client), opened(client)
    close(client, b, "rework")
    assert close(client, a, "use_as_is")["cLotStatus"] == "on_hold"
    assert _status(client, "B1", "released", "reworked").status_code == 200


def test_a_rework_is_not_forgotten_when_another_one_is_reopened(client):
    a, b = opened(client), opened(client)
    close(client, a, "rework")
    close(client, b, "rework")
    assert client.post(f"{NC}/{b}/reopen", json={"cComment": "second look"}).status_code == 200
    closed = close(client, b, "use_as_is")
    assert closed["cLotStatus"] == "on_hold" and closed["history"][-2]["cAction"] == "lot_kept"
    assert lot(client) == ("on_hold", a)


def test_a_rework_counts_even_when_it_did_not_ask_for_the_hold(client):
    close(client, opened(client, lHoldLot=False), "rework")
    assert close(client, opened(client), "use_as_is")["cLotStatus"] == "on_hold"  # the safe side
    assert _status(client, "B1", "released", "reworked").status_code == 200


def test_a_rework_done_before_the_lot_was_released_by_hand_is_over(client):
    close(client, opened(client), "rework")
    assert _status(client, "B1", "released", "reworked").status_code == 200
    assert close(client, opened(client), "use_as_is")["cLotStatus"] == "released"


def test_the_one_that_keeps_the_hold_is_not_deleted_nor_moved_to_another_lot(client):
    a, b = opened(client), opened(client)
    close(client, a, "use_as_is")
    r = client.delete(f"{NC}/{b}")
    assert (r.status_code, r.get_json()["error"]) == (409, "nc_holds_lot")
    r = client.put(f"{NC}/{b}", json={"cLot": "B2"})
    assert (r.status_code, r.get_json()["error"]) == (409, "nc_holds_lot")
    assert lot(client) == ("on_hold", b)


def test_two_closed_at_the_same_time_release_the_lot_once(app, client):
    from sqlalchemy import text

    from powererp import database

    a, b = opened(client), opened(client)
    with database.engine.connect() as con:
        row = con.execute(text("SELECT id FROM lot_status WHERE lower(lot) = 'b1'")).scalar_one()
    users = _sessions(app)
    body = {"cDisposition": "use_as_is", "cAction": "done"}
    answers = contend(
        "SELECT 1 FROM lot_status WHERE id = :id FOR UPDATE",
        row,
        *[lambda c=c, no=no: c.post(f"{NC}/{no}/close", json=body) for c, no in zip(users, (a, b), strict=True)],
    )
    assert [s for s, _b in answers] == [200, 200], answers
    assert lot(client)[0] == "released"
