"""Production, phase 1 (docs/decisions/0049), through the API: the report counted once and confirmed above the order,
the report reversed with its goods, materials and genealogy, the return, the completion, the versions of the recipes
and the orders. The figures themselves: tests/unit/test_phase1_production_costs.py."""

from decimal import Decimal

import pytest
from test_crm_concurrency import _sessions, contend
from test_production_floor import URL, _approved_copy, _moves, _stock, do_required_steps

V1 = "/api/v1/production-orders"
BREAD = "PAIN-BL-675"
ORDER = "SELECT 1 FROM production_orders WHERE id = :id FOR UPDATE"


@pytest.fixture
def order(client):
    _stock(client)
    r = client.post(URL, json={"cProduct": BREAD, "dQty": "400"})
    assert r.status_code == 201, r.get_json()
    no = r.get_json()["iNo"]
    assert client.post(f"{URL}/{no}/release", json={}).status_code == 200
    return no


def ok(r, status=200):
    assert r.status_code == status, r.get_json()
    return r.get_json()


def refused(r):
    b = r.get_json()
    return r.status_code, b["error"], b.get("field")


def report(client, no, qty, **over):
    return client.post(f"{URL}/{no}/report", json={"dQty": str(qty), **over})


def reverse(client, no, n, **over):
    return client.post(f"{V1}/{no}/report/reverse", json={"iReport": n, **over})


def on_hand(client, product):
    rows = client.get(f"/api/inventory/stock?f_cProduct={product}&size=100").get_json()["items"]
    return {r["cLot"]: Decimal(r["dQtyOnHand"]) for r in rows if Decimal(r["dQtyOnHand"])}


# ------------------------------------------------------------------ the report
def test_a_report_above_the_order_is_confirmed_and_an_absurd_one_refused(client, order):
    ok(client.post(f"{URL}/{order}/issue", json={}))
    r = report(client, order, 401)
    assert refused(r) == (409, "over_production", "dQty") and r.get_json()["detail"] == "400"
    r = report(client, order, 40000, lConfirmOver=True)
    assert refused(r) == (422, "over_production_limit", "dQty") and r.get_json()["detail"] == "500"
    assert not [m for m in _moves(client, order) if m["cProduct"] == BREAD]
    assert ok(report(client, order, 410, lConfirmOver=True))["dQtyDone"] == "410"


def test_a_report_sent_twice_with_the_same_key_counts_once(client, order):
    ok(client.post(f"{URL}/{order}/issue", json={}))
    key = {"Idempotency-Key": "report-1"}
    first = client.post(f"{URL}/{order}/report", json={"dQty": "50"}, headers=key)
    again = client.post(f"{URL}/{order}/report", json={"dQty": "50"}, headers=key)
    assert ok(again) == ok(first) and again.headers["Idempotent-Replayed"] == "true"
    assert ok(client.get(f"{URL}/{order}"))["dQtyDone"] == "50"
    other = client.post(f"{URL}/{order}/report", json={"dQty": "60"}, headers=key)
    assert refused(other)[:2] == (422, "idempotency_mismatch")


def test_reports_at_the_same_time_are_all_counted(app, client, order):
    from sqlalchemy import text

    from powererp import database

    ok(client.post(f"{URL}/{order}/issue", json={}))
    with database.engine.connect() as con:
        row = con.execute(text("SELECT id FROM production_orders WHERE no = :no"), {"no": order}).scalar_one()
    users = _sessions(app, 3)
    answers = contend(ORDER, row, *[lambda c=c: report(c, order, 150) for c in users])
    # 150 + 150 are made; the third sees them and asks to confirm
    assert sorted(a[0] for a in answers) == [200, 200, 409], answers
    o = ok(client.get(f"{URL}/{order}"))
    assert (o["dQtyDone"], sorted(x["iReport"] for x in o["outputs"])) == ("300", [1, 2])
    assert sum(on_hand(client, BREAD).values()) >= 300


# ------------------------------------------------------------------ reverse a report
def test_a_report_reversed_puts_everything_back(client, order):
    ok(client.post(f"{URL}/{order}/issue", json={}))
    bags = on_hand(client, "SAC-PAIN")
    before = ok(client.get(f"{URL}/{order}"))
    o = ok(report(client, order, 200))
    lot = o["outputs"][0]["cLot"]
    assert on_hand(client, BREAD)[lot] == 200 and on_hand(client, "SAC-PAIN") != bags
    o = ok(reverse(client, order, 1, cComment="counted twice"))
    assert lot not in on_hand(client, BREAD) and on_hand(client, "SAC-PAIN") == bags
    same = ("dQtyDone", "cLot", "dActCost")
    assert {k: o[k] for k in same} == {k: before[k] for k in same}
    assert Decimal(o["dReportedCost"]) == 0 and Decimal(o["dVariance"] or 0) == 0
    assert [m["dQtyIssued"] for m in o["materials"]] == [m["dQtyIssued"] for m in before["materials"]]
    assert o["history"][-1]["cAction"] == "reverse" and "counted twice" in o["history"][-1]["cComment"]
    # the movements stay, each with its opposite
    kinds = [m["cType"] for m in _moves(client, order) if m["cProduct"] in (BREAD, "SAC-PAIN")]
    assert sorted(kinds) == ["ADJ", "ADJ", "IN", "OUT"]
    # the genealogy: the flour no longer reaches the lot, the lot no longer comes from the order
    t = ok(client.get(f"/api/traceability?product=FARINE-T55&lot={o['issues'][0]['cLot']}"))
    assert (BREAD, lot) not in {(n["cProduct"], n["cLot"]) for n in t["recall"]["lots"]}
    t = ok(client.get(f"/api/traceability?product={BREAD}&lot={lot}"))
    assert t["origin"]["sources"] == [] and t["origin"]["inputs"] == []
    assert refused(reverse(client, order, 1)) == (409, "report_reversed", "iReport")
    # reported again, right this time: the genealogy and the cost are back
    o = ok(report(client, order, 400))
    assert Decimal(o["dReportedCost"]) + Decimal(o["dVariance"]) == Decimal(o["dActCost"])
    t = ok(client.get(f"/api/traceability?product={BREAD}&lot={lot}"))
    assert [s["dQty"] for s in t["origin"]["sources"]] == ["400"] and t["origin"]["inputs"]


def test_a_report_reversed_is_no_consumption_in_the_kpi(client, order):
    def used():
        found, todo = [], [ok(client.get("/api/kpi/scor"))]
        while todo:
            x = todo.pop()
            if isinstance(x, dict) and x.get("key") == "inventory_turns":
                found.append(x["num"])
            todo += list(x.values()) if isinstance(x, dict) else x if isinstance(x, list) else []
        return found

    ok(client.post(f"{URL}/{order}/issue", json={}))
    before = used()
    ok(report(client, order, 400))
    assert before and used() != before  # the materials the report took
    ok(reverse(client, order, 1))
    assert used() == before  # they came back, and the bread was not consumed
    moves = [m for m in _moves(client, order) if m["cProduct"] == BREAD]
    assert sorted((m["cType"], m["dQty"]) for m in moves) == [("ADJ", "-400"), ("IN", "400")]


def test_reverse_is_refused_when_the_goods_are_gone_or_the_order_is_completed(client, order):
    ok(client.post(f"{URL}/{order}/issue", json={}))
    out = ok(report(client, order, 400))["outputs"][0]
    assert refused(reverse(client, order, 0)) == (422, "required", "iReport")
    assert refused(reverse(client, order, 7)) == (422, "unknown_ref", "iReport")
    body = {"cType": "OUT", "cProduct": BREAD, "dQty": "1", "cReason": "SCRAP"}
    body |= {k: out[k] for k in ("cWarehouse", "cLocation", "cLot")}
    ok(client.post("/api/stock-movements", json=body), 201)
    n = len(_moves(client, order))
    r = reverse(client, order, 1)
    assert refused(r) == (409, "report_not_on_hand", "iReport") and "399 < 400" in r.get_json()["detail"]
    assert len(_moves(client, order)) == n
    do_required_steps(client, order)
    ok(client.post(f"{URL}/{order}/complete", json={}))
    assert refused(reverse(client, order, 1))[:2] == (409, "invalid_status")


def test_reverse_needs_the_permission_to_report(app, admin, client, order):
    from conftest import role

    role("SEEONLY", ["prod.orders:view", "prod.orders:release"])
    ok(
        admin.post("/api/users", json={"username": "see1", "name": "S", "role": "SEEONLY", "password": "Secret-123"}),
        201,
    )
    c = app.test_client()
    ok(c.post("/api/auth/login", json={"username": "see1", "password": "Secret-123"}))
    assert reverse(c, order, 1).status_code == 403


# ------------------------------------------------------------------ return, completion
def test_what_the_quantity_made_needed_is_not_given_back(client, order):
    o = ok(client.post(f"{URL}/{order}/issue", json={}))
    yeast = next(i for i in o["issues"] if i["cComponent"] == "LEVURE")
    ok(report(client, order, 400))
    body = {k: yeast[k] for k in ("iSeq", "cLot", "cLocation")} | {"dQty": yeast["dQty"]}
    r = client.post(f"{URL}/{order}/return", json=body)
    assert refused(r) == (409, "material_used", "dQty") and r.get_json()["detail"] == "0"
    lot = o["issues"][0]["cLot"]
    t = ok(client.get(f"/api/traceability?product=LEVURE&lot={yeast['cLot']}"))
    assert BREAD in {n["cProduct"] for n in t["recall"]["lots"]} and lot
    ok(reverse(client, order, 1))
    ok(client.post(f"{URL}/{order}/return", json=body))


def test_completing_without_the_materials_asks_first(client, order):
    ok(report(client, order, 400))
    do_required_steps(client, order)
    r = client.post(f"{URL}/{order}/complete", json={})
    assert refused(r) == (409, "materials_never_issued", "materials")
    assert "FARINE-T55" in r.get_json()["detail"] and "SAC-PAIN" not in r.get_json()["detail"]
    assert ok(client.post(f"{URL}/{order}/complete", json={"lConfirm": True}))["cStatus"] == "completed"


def test_materials_issued_after_the_report_go_into_the_bread(client, order):
    first = ok(report(client, order, 400))
    o = ok(client.post(f"{URL}/{order}/issue", json={}))
    assert Decimal(o["dReportedCost"]) == Decimal(o["dActCost"]) > Decimal(first["dReportedCost"])
    assert (o["dVariance"], o["dWip"]) == ("0.00", "0.00")
    late = o["outputs"][-1]
    m = ok(client.get(f"/api/stock-movements/{late['iMovement']}"))
    assert (m["cType"], m["cProduct"], m["dValue"]) == ("VAL", BREAD, late["dValue"])


# ------------------------------------------------------------------ versions
def test_every_step_of_an_order_gives_it_a_new_version_and_an_old_one_is_refused(client):
    _stock(client)
    r = client.post(URL, json={"cProduct": BREAD, "dQty": "400"})
    no, seen = ok(r, 201)["iNo"], [ok(r, 201)["iVersion"]]
    assert r.headers["ETag"] == '"1"'
    seen.append(ok(client.put(f"{URL}/{no}", json={"cNotes": "a", "iVersion": 1}))["iVersion"])
    stale = client.put(f"{URL}/{no}", json={"cNotes": "b", "iVersion": 1})
    assert refused(stale) == (409, "stale_version", "iVersion") and stale.get_json()["detail"] == "2"
    assert refused(client.put(f"{URL}/{no}", json={}, headers={"If-Match": '"1"'}))[1] == "stale_version"
    seen.append(ok(client.put(f"{URL}/{no}", json={"cNotes": "c"}))["iVersion"])  # not sent: not checked
    seen.append(ok(client.post(f"{URL}/{no}/release", json={}))["iVersion"])
    o = ok(client.post(f"{URL}/{no}/issue", json={}))
    seen.append(o["iVersion"])
    yeast = next(i for i in o["issues"] if i["cComponent"] == "LEVURE")
    back = {k: yeast[k] for k in ("iSeq", "cLot", "cLocation")} | {"dQty": "0.1"}
    seen.append(ok(client.post(f"{URL}/{no}/return", json=back))["iVersion"])
    seen.append(ok(report(client, no, 100))["iVersion"])
    seen.append(ok(reverse(client, no, 1))["iVersion"])
    assert seen == list(range(1, 9))
    ok(report(client, no, 100))
    do_required_steps(client, no)  # each record is a change
    before = ok(client.get(f"{URL}/{no}"))["iVersion"]
    assert before > 10
    ok(client.post(f"{URL}/{no}/complete", json={}))
    assert client.get(f"{URL}/{no}").headers["ETag"] == f'"{before + 1}"'


def test_every_change_of_a_recipe_gives_it_a_new_version(client, admin):
    url = f"/api/recipes/{BREAD}/" + ok(client.post(f"/api/recipes/{BREAD}/A/copy", json={}), 201)["cRevision"]
    assert ok(client.get(url))["iVersion"] == 1
    assert ok(client.put(url, json={"dYieldPct": "97", "iVersion": 1}))["iVersion"] == 2
    stale = client.put(url, json={"dYieldPct": "96", "iVersion": 1})
    assert refused(stale) == (409, "stale_version", "iVersion")
    assert refused(client.put(url, json={"dYieldPct": "96"}, headers={"If-Match": '"1"'}))[1] == "stale_version"
    assert ok(client.get(url))["dYieldPct"] == "97"
    assert ok(client.post(f"{url}/submit", json={}))["iVersion"] == 3
    was = ok(client.get(f"/api/recipes/{BREAD}/A"))["iVersion"]
    assert ok(admin.post(f"{url}/approve", json={}))["iVersion"] == 4
    assert ok(client.get(f"/api/recipes/{BREAD}/A"))["iVersion"] == was + 1  # no longer the default one


@pytest.mark.parametrize("share", ["-10", "100.5"])
def test_a_cost_share_out_of_0_to_100_is_refused(client, admin, share):
    rev = ok(client.post(f"/api/recipes/{BREAD}/A/copy", json={}), 201)["cRevision"]
    out = {"cProduct": "SEL-FIN", "cKind": "byproduct", "dQtyPer": "1", "cUOM": "KG", "dCostPct": share}
    r = client.put(f"/api/recipes/{BREAD}/{rev}", json={"outputs": [out]})
    assert refused(r) == (422, "out_of_range", "outputs") and "dCostPct" in r.get_json()["detail"]


def test_a_co_product_is_reversed_with_its_report(client, admin):
    _stock(client)
    crumbs = {"cCode": "MIETTES-T", "cDescFR": "Miettes", "cDescEN": "Crumbs", "cCategory": "PAP", "lStocked": True}
    crumbs |= {k: "KG" for k in ("cStockUOM", "cPurchaseUOM", "cSalesUOM")}
    ok(client.post("/api/products", json=crumbs), 201)
    out = {"cProduct": "MIETTES-T", "cKind": "byproduct", "dQtyPer": "4", "cUOM": "KG", "dCostPct": "10"}
    rev = _approved_copy(client, admin, {"outputs": [out]})
    no = ok(client.post(URL, json={"cProduct": BREAD, "cRevision": rev, "dQty": "400"}), 201)["iNo"]
    ok(client.post(f"{URL}/{no}/release", json={}))
    ok(client.post(f"{URL}/{no}/issue", json={}))
    had = on_hand(client, "MIETTES-T")
    ok(report(client, no, 400))
    assert on_hand(client, "MIETTES-T") != had
    o = ok(reverse(client, no, 1))
    assert on_hand(client, "MIETTES-T") == had and o["coproducts"][0]["dQtyDone"] == "0"
    assert abs(Decimal(o["dReportedCost"])) <= Decimal("0.02")
