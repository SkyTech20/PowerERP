"""The shop floor of the production orders (M3b): issue by lot (FEFO), return, report with a new lot, backflush,
complete / close with the actual cost, the stock movements PROD."""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from powererp.container import container_of
from powererp.core.values import round_half_up, today_date

URL = "/api/production-orders"


def day(n: int = 0) -> str:
    """The business day + n days (not the machine's day: docs/decisions/0019). The shop floor posts on the business
    day (or back to the release), never later (0012)."""
    return (today_date() + timedelta(days=n)).isoformat()


STOCK = [  # product, location, lot, expiry, qty, cost
    ("FARINE-T55", "A-02-01-A", "F-LATE", day(90), "100", "0.90"),
    ("FARINE-T55", "B-01-02-A", "F-SOON", day(21), "100", "0.80"),
    ("LEVURE", "A-01-01-B", "LV1", day(60), "10", "6.00"),
    ("SEL-FIN", "A-01-02-A", "S1", "", "10", "1.00"),
    ("SAC-PAIN", "A-01-01-A", "", "", "1000", "0.05"),
]


def _stock(client):
    for prod, loc, lot, exp, qty, cost in STOCK:
        body = {"cType": "IN", "cProduct": prod, "dQty": qty, "cWarehouse": "ENT-01", "cLocation": loc}
        body.update({"cLot": lot, "dExpiry": exp, "dUnitCost": cost, "dDate": "2026-11-20"})
        r = client.post("/api/stock-movements", json=body)
        assert r.status_code in (200, 201), r.get_json()


@pytest.fixture
def order(client):
    _stock(client)
    o = client.post(URL, json={"cProduct": "PAIN-BL-675", "dQty": "400", "dStart": "2026-12-01"}).get_json()
    assert client.post(f"{URL}/{o['iNo']}/release", json={}).status_code == 200
    return o["iNo"]


def do_required_steps(client, no):
    """Record every required step of the order within its limits (completing needs them: docs/decisions/0011)."""
    from conftest import ADMIN_PASSWORD

    for _ in range(40):
        board = client.get(f"{URL}/{no}/steps").get_json()
        todo = [s for s in board["steps"] if s.get("lRequired") and s["cState"] not in ("done", "skipped")]
        if not todo:
            return
        s = todo[0]
        body = {"iOpSeq": s["iOpSeq"], "iStep": s["iStep"], "cValue": ""}
        if s["cKind"] in ("parameter", "measure", "check"):
            if s["cKind"] == "check" or s.get("cDataType") == "yes_no":
                body["cValue"] = "yes"
            elif s.get("cDataType") == "list":
                body["cValue"] = s["cOptions"].split(",")[0].strip()
            else:
                lo = float(s["dMin"]) if s.get("dMin") not in ("", None) else None
                hi = float(s["dMax"]) if s.get("dMax") not in ("", None) else None
                v = (
                    (lo + hi) / 2
                    if lo is not None and hi is not None
                    else (lo + 1 if lo is not None else (hi or 2) - 1)
                )
                body["cValue"] = str(v)
        if s.get("lSecondSignature") or s["cKind"] == "signature":
            body.update(cSecondUser="admin", cSecondPassword=ADMIN_PASSWORD)
        if s.get("cFrequency") == "per_lot":
            body["cLot"] = client.get(f"{URL}/{no}").get_json()["cLot"]
        r = client.post(f"{URL}/{no}/steps/record", json=body)
        assert r.status_code == 200, (s, r.get_json())
    raise AssertionError("required steps left")


def _moves(client, no):
    rows = client.get("/api/stock-movements?size=500").get_json()["items"]
    return [m for m in rows if m["cDocType"] == "PROD" and m["cDocNo"] == str(no)]


def test_issue_check_takes_the_lots_expiring_first_and_moves_nothing(client, order):
    r = client.post(f"{URL}/{order}/issue/check", json={"dDate": day()}).get_json()
    assert r["ok"], r
    flour = [(a["cLot"], float(a["dQty"])) for a in r["allocations"] if a["cComponent"] == "FARINE-T55"]
    assert flour == [("F-SOON", 100.0), ("F-LATE", pytest.approx(73.4694))]
    assert {a["cComponent"] for a in r["allocations"]} == {"FARINE-T55", "LEVURE", "SEL-FIN"}  # SAC-PAIN: backflush
    assert _moves(client, order) == []
    assert client.get(f"{URL}/{order}").get_json()["cStatus"] == "released"


def test_issue_report_complete_close(client, order):
    r = client.post(f"{URL}/{order}/issue", json={"dDate": day()})
    assert r.status_code == 200, r.get_json()
    o = r.get_json()
    assert o["cStatus"] == "in_progress"
    assert [h["cAction"] for h in o["history"]][-1] == "start"
    mats = {m["cComponent"]: m for m in o["materials"]}
    assert float(mats["FARINE-T55"]["dQtyIssued"]) == pytest.approx(173.4694)
    assert float(mats["SAC-PAIN"]["dQtyIssued"]) == 0
    assert {i["cLot"] for i in o["issues"]} == {"F-SOON", "F-LATE", "LV1", "S1"}
    assert all(i["iMovement"] and float(i["dValue"]) > 0 for i in o["issues"])
    assert float(o["dActMaterialCost"]) == pytest.approx(sum(float(i["dValue"]) for i in o["issues"]), abs=0.01)
    # nothing left to issue
    assert client.post(f"{URL}/{order}/issue", json={}).get_json()["error"] == "nothing_to_issue"
    # report 200 of the 400: the bags are backflushed for 200, the bread goes in with its lot and expiry
    r = client.post(f"{URL}/{order}/report", json={"dQty": "200", "dDate": day()})
    assert r.status_code == 200, r.get_json()
    o = r.get_json()
    out = o["outputs"][0]
    assert (out["cLot"], out["dExpiry"], out["cWarehouse"], float(out["dQty"])) == ("MO1", day(7), "ENT-01", 200)
    assert out["cLocation"] and out["iMovement"]
    assert o["cLot"] == "MO1" and float(o["dQtyDone"]) == 200
    bags = [i for i in o["issues"] if i["cKind"] == "backflush"]
    assert len(bags) == 1 and float(bags[0]["dQty"]) == pytest.approx(204.0816, abs=1e-3)
    stock = client.get("/api/inventory/stock?f_cProduct=PAIN-BL-675&size=100").get_json()["items"]
    assert any(s["cLot"] == "MO1" and float(s["dQtyOnHand"]) == 200 for s in stock)
    kinds = sorted((m["cType"], m["cProduct"]) for m in _moves(client, order))
    assert ("IN", "PAIN-BL-675") in kinds and kinds.count(("OUT", "FARINE-T55")) == 2
    # a cancelled or draft order can no longer be reached once the stock moved
    assert client.post(f"{URL}/{order}/cancel", json={}).status_code == 409
    # complete (once the required steps are recorded), reopen, complete, close: the actual cost is kept
    r = client.post(f"{URL}/{order}/complete", json={})
    assert (r.status_code, r.get_json()["error"]) == (409, "steps_missing")
    do_required_steps(client, order)
    assert client.post(f"{URL}/{order}/complete", json={}).get_json()["cStatus"] == "completed"
    assert client.post(f"{URL}/{order}/report", json={"dQty": "1"}).status_code == 409  # no report once completed
    assert client.post(f"{URL}/{order}/reopen", json={}).get_json()["cStatus"] == "in_progress"
    client.post(f"{URL}/{order}/complete", json={})
    o = client.post(f"{URL}/{order}/close", json={"cComment": "ok"}).get_json()
    assert o["cStatus"] == "closed" and o["dClosed"] and o["cClosedBy"]
    est = float(o["dEstUnitCost"]) * 200
    assert float(o["dVariance"]) == pytest.approx(float(o["dActCost"]) - est, abs=0.02)
    assert float(o["dActUnitCost"]) == pytest.approx(float(o["dActCost"]) / 200, abs=1e-3)
    assert [h["cAction"] for h in o["history"]] == [
        "created",
        "release",
        "start",
        "complete",
        "reopen",
        "complete",
        "close",
    ]


def test_issue_lines_and_return(client, order):
    r = client.post(f"{URL}/{order}/issue", json={"lines": [{"iSeq": 10, "dQty": "120"}], "dDate": day()})
    o = r.get_json()
    flour = [(i["cLot"], float(i["dQty"])) for i in o["issues"]]
    assert flour == [("F-SOON", 100), ("F-LATE", 20)]
    # give back 5 of F-LATE: into its lot and location, at its cost
    r = client.post(f"{URL}/{order}/return", json={"iSeq": 10, "cLot": "F-LATE", "cLocation": "A-02-01-A", "dQty": "5"})
    assert r.status_code == 200, r.get_json()
    o = r.get_json()
    back = o["issues"][-1]
    assert back["cKind"] == "return" and float(back["dQty"]) == -5 and float(back["dValue"]) < 0
    assert float(o["materials"][0]["dQtyIssued"]) == 115
    over = client.post(
        f"{URL}/{order}/return", json={"iSeq": 10, "cLot": "F-LATE", "cLocation": "A-02-01-A", "dQty": "50"}
    )
    assert over.status_code == 409 and over.get_json()["error"] == "over_return"
    none = client.post(f"{URL}/{order}/return", json={"iSeq": 20, "cLot": "LV1", "cLocation": "A-01-01-B", "dQty": "1"})
    assert none.get_json()["error"] == "not_issued"


@pytest.mark.parametrize(
    "path, body, status, error",
    [
        ("issue", {"lines": [{"iSeq": 10, "dQty": "500"}]}, 409, "insufficient_stock"),
        ("issue", {"lines": [{"iSeq": 99, "dQty": "1"}]}, 400, "unknown_ref"),
        ("issue", {"lines": [{"iSeq": 10, "dQty": "-1"}]}, 400, "positive"),
        ("report", {"dQty": "0"}, 400, "positive"),
        ("report", {}, 400, "required"),
        ("issue", {"dDate": "2026-13-45"}, 400, "invalid_date"),
    ],
)
def test_refused_and_nothing_moves(client, order, path, body, status, error):
    r = client.post(f"{URL}/{order}/{path}", json=body)
    assert (r.status_code, r.get_json()["error"]) == (status, error)
    assert _moves(client, order) == []


def test_an_expired_lot_is_never_used(app, client, order):
    floor = container_of(app).get("shop_floor")
    floor.today = lambda: day(22)  # F-SOON expired yesterday (the expiry is checked on the real today)
    try:
        r = client.post(f"{URL}/{order}/issue/check", json={}).get_json()
    finally:
        floor.today = lambda: day(0)
    assert [a["cLot"] for a in r["allocations"] if a["cComponent"] == "FARINE-T55"] == ["F-LATE"]
    assert r["problems"][0]["cComponent"] == "FARINE-T55"  # 100 left only


def test_a_draft_has_no_shop_floor(client):
    o = client.post(URL, json={"cProduct": "PAIN-BL-675", "dQty": "100"}).get_json()
    assert client.post(f"{URL}/{o['iNo']}/issue", json={}).status_code == 409
    assert client.post(f"{URL}/{o['iNo']}/complete", json={}).status_code == 409


def test_complete_needs_a_quantity_made(client, order):
    client.post(f"{URL}/{order}/issue", json={"lines": [{"iSeq": 30, "dQty": "1"}]})
    r = client.post(f"{URL}/{order}/complete", json={})
    assert (r.status_code, r.get_json()["error"]) == (409, "nothing_made")


# ------------------------------------------------------------------ production review (0010, 0011, 0012)
def test_a_posting_date_in_the_future_or_before_the_release_is_refused(client, order):
    r = client.post(f"{URL}/{order}/issue", json={"dDate": day(1)})
    assert (r.status_code, r.get_json()["error"]) == (400, "future_date")
    r = client.post(f"{URL}/{order}/report", json={"dQty": "1", "dDate": day(-1)})  # released today
    assert (r.status_code, r.get_json()["error"]) == (400, "before_release")
    assert _moves(client, order) == []


def test_an_order_below_the_minimum_batch_is_refused(client):
    r = client.post(URL, json={"cProduct": "PAIN-BL-675", "dQty": "10"})
    assert (r.status_code, r.get_json()["error"]) == (400, "below_min_batch")


def test_a_report_without_the_lot_controlled_materials_warns_or_is_refused(client, admin, order):
    r = client.post(f"{URL}/{order}/report", json={"dQty": "10"})
    assert r.status_code == 200, r.get_json()
    warned = {w["cComponent"] for w in r.get_json()["warnings"]}
    assert "FARINE-T55" in warned and "SAC-PAIN" not in warned  # backflushed: not a warning
    # a recipe that requires them first: refused, nothing moves
    rev = _approved_copy(client, admin, {"lStrictIssue": True})
    o = client.post(URL, json={"cProduct": "PAIN-BL-675", "cRevision": rev, "dQty": "200"}).get_json()
    assert client.post(f"{URL}/{o['iNo']}/release", json={}).status_code == 200
    r = client.post(f"{URL}/{o['iNo']}/report", json={"dQty": "10"})
    assert (r.status_code, r.get_json()["error"]) == (409, "materials_not_issued")
    assert _moves(client, o["iNo"]) == []


def _approved_copy(client, admin, changes):
    """A new approved version of the white bread with these changes (submitted by the API key, approved by admin)."""
    rev = client.post("/api/recipes/PAIN-BL-675/A/copy", json={"cComment": "test"}).get_json()["cRevision"]
    url = f"/api/recipes/PAIN-BL-675/{rev}"
    r = client.put(url, json=changes)
    assert r.status_code == 200, r.get_json()
    assert client.post(f"{url}/submit", json={}).status_code == 200
    r = admin.post(f"{url}/approve", json={})
    assert r.status_code == 200, r.get_json()
    return rev


def test_co_products_and_by_products_go_into_the_stock_with_their_share_of_the_cost(client, admin):
    _stock(client)
    crumbs = {
        "cCode": "MIETTES-T",
        "cDescFR": "Miettes",
        "cDescEN": "Crumbs",
        "cStockUOM": "KG",
        "cPurchaseUOM": "KG",
        "cSalesUOM": "KG",
        "cCategory": "PAP",
    }
    crumbs.update({"lStocked": True, "lLotControl": True, "lExpiryControl": True, "iShelfLifeDays": 30})
    r = client.post("/api/products", json=crumbs)
    assert r.status_code == 201, r.get_json()
    out = {"cProduct": "MIETTES-T", "cKind": "byproduct", "dQtyPer": "4", "cUOM": "KG", "dCostPct": "10"}
    rev = _approved_copy(client, admin, {"outputs": [out]})
    o = client.post(URL, json={"cProduct": "PAIN-BL-675", "cRevision": rev, "dQty": "400"}).get_json()
    no = o["iNo"]
    assert [(c["cProduct"], c["cKind"], c["dQtyPlanned"], c["cUOM"]) for c in o["coproducts"]] == [
        ("MIETTES-T", "byproduct", "8", "KG")
    ]
    assert client.post(f"{URL}/{no}/release", json={}).status_code == 200
    assert client.post(f"{URL}/{no}/issue", json={}).status_code == 200
    for qty in ("150", "250"):  # two partial reports: their cents add up on the cumulative cost (0004, 0010)
        r = client.post(f"{URL}/{no}/report", json={"dQty": qty})
        assert r.status_code == 200, r.get_json()
        o = r.get_json()
        values = sum(Decimal(x["dValue"]) for x in o["outputs"])
        assert values == Decimal(o["dReportedCost"])  # exactly, after every report
    crumbs = [x for x in o["outputs"] if x["cProduct"] == "MIETTES-T"]
    bread = next(x for x in o["outputs"] if x["cProduct"] == "PAIN-BL-675")
    crumb = crumbs[-1]
    assert (bread["cKind"], crumb["cKind"], crumb["cLot"]) == ("main", "byproduct", bread["cLot"])
    assert sum(Decimal(x["dQty"]) for x in crumbs) == 8
    assert crumb["dExpiry"] == day(30) and crumb["iMovement"]
    assert o["coproducts"][0]["dQtyDone"] == "8"
    assert Decimal(o["dReportedCost"]) == Decimal(o["dActCost"])  # the whole actual cost went into the stock
    assert sum(Decimal(x["dValue"]) for x in crumbs) == round_half_up(Decimal(o["dReportedCost"]) * Decimal("0.1"), 2)
    stock = client.get("/api/inventory/stock?f_cProduct=MIETTES-T&size=10").get_json()["items"]
    assert sum(float(s["dQtyOnHand"]) for s in stock) == 8
    # made as estimated: the by-product's share is no overrun
    assert abs(float(o["dVariance"])) < abs(float(o["dActCost"])) * 0.10
    # traceability: the by-product lot comes from the order and the flour; the flour reaches it
    t = client.get(f"/api/traceability?product=MIETTES-T&lot={crumb['cLot']}").get_json()
    sources = {(x["cKind"], x["cOutputKind"], x["iOrder"]) for x in t["origin"]["sources"]}  # one per report
    assert sources == {("production", "byproduct", no)} and len(t["origin"]["sources"]) == 2
    assert len(t["origin"]["inputs"]) == len({(i["cProduct"], i["cLot"]) for i in t["origin"]["inputs"]})  # once
    assert ("FARINE-T55", "F-SOON") in {(i["cProduct"], i["cLot"]) for i in t["origin"]["inputs"]}
    f = client.get("/api/traceability?product=FARINE-T55&lot=F-SOON").get_json()
    assert ("MIETTES-T", crumb["cLot"]) in {(n["cProduct"], n["cLot"]) for n in f["recall"]["lots"]}


def test_complete_close_and_reopen_need_their_own_permission(app, admin, client, order):
    from test_permissions import _role

    client.post(f"{URL}/{order}/issue", json={})
    client.post(f"{URL}/{order}/report", json={"dQty": "400"})
    do_required_steps(client, order)
    _role("RELONLY", ["prod.orders:view", "prod.orders:release"])
    r = admin.post("/api/users", json={"username": "rel1", "name": "Rel", "role": "RELONLY", "password": "Secret-123"})
    assert r.status_code == 201, r.get_json()
    c = app.test_client()
    assert c.post("/api/auth/login", json={"username": "rel1", "password": "Secret-123"}).status_code == 200
    assert c.post(f"{URL}/{order}/complete", json={}).status_code == 403
    assert client.post(f"{URL}/{order}/complete", json={}).status_code == 200
    assert c.post(f"{URL}/{order}/close", json={}).status_code == 403
    assert c.post(f"{URL}/{order}/reopen", json={}).status_code == 403


def test_an_evening_post_uses_the_business_day_not_the_utc_one(client, monkeypatch):
    """Released and reported at 20:30 in Toronto = 01:30 UTC the next day (docs/decisions/0019)."""
    from datetime import UTC, datetime

    from powererp.core import values

    monkeypatch.setenv("ERP_TIMEZONE", "America/Toronto")
    instant = datetime.combine(date.today() + timedelta(days=1), datetime.min.time(), UTC).replace(hour=1, minute=30)
    monkeypatch.setattr(values, "_clock", lambda: instant)
    local = values.today()
    assert local == date.today().isoformat()
    _stock(client)
    o = client.post(URL, json={"cProduct": "PAIN-BL-675", "dQty": "400"}).get_json()
    o = client.post(f"{URL}/{o['iNo']}/release", json={}).get_json()
    assert o["dReleased"].startswith(local) and o["dStart"] == local
    r = client.post(f"{URL}/{o['iNo']}/report", json={"dQty": "10", "dDate": local})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["outputs"][0]["dExpiry"] == (date.today() + timedelta(days=7)).isoformat()
    tomorrow = (date.today() + timedelta(days=1)).isoformat()  # the UTC date
    r = client.post(f"{URL}/{o['iNo']}/report", json={"dQty": "10", "dDate": tomorrow})
    assert (r.status_code, r.get_json()["error"]) == (400, "future_date")


def test_a_typed_expiry_stays_within_the_shelf_life(client, order):
    for exp, err in ((day(-1), "expiry_before_day"), (day(8), "expiry_after_shelf_life")):  # shelf life: 7 days
        r = client.post(f"{URL}/{order}/report", json={"dQty": "10", "dExpiry": exp})
        assert (r.status_code, r.get_json()["error"]) == (400, err)
    r = client.post(f"{URL}/{order}/report", json={"dQty": "10", "dExpiry": day(5)})
    assert r.status_code == 200 and r.get_json()["outputs"][0]["dExpiry"] == day(5)


def test_the_share_of_a_co_product_not_stocked_is_never_taken_again(client, admin):
    """Two partial reports: the bread takes 80 % of each, the waste (not stocked) 20 % stays an expense."""
    _stock(client)
    waste = {"cCode": "DECHETS-T", "cDescFR": "Déchets", "cDescEN": "Waste", "cStockUOM": "KG", "cPurchaseUOM": "KG"}
    waste.update({"cSalesUOM": "KG", "cCategory": "PAP", "lStocked": False})
    r = client.post("/api/products", json=waste)
    assert r.status_code == 201, r.get_json()
    out = {"cProduct": "DECHETS-T", "cKind": "byproduct", "dQtyPer": "2", "cUOM": "KG", "dCostPct": "20"}
    rev = _approved_copy(client, admin, {"outputs": [out]})
    no = client.post(URL, json={"cProduct": "PAIN-BL-675", "cRevision": rev, "dQty": "400"}).get_json()["iNo"]
    assert client.post(f"{URL}/{no}/release", json={}).status_code == 200
    assert client.post(f"{URL}/{no}/issue", json={}).status_code == 200
    for _ in range(2):
        r = client.post(f"{URL}/{no}/report", json={"dQty": "200"})
        assert r.status_code == 200, r.get_json()
    o = r.get_json()
    assert {x["cProduct"] for x in o["outputs"]} == {"PAIN-BL-675"}  # nothing of the waste goes into the stock
    first, second = (float(x["dValue"]) for x in o["outputs"])
    # the waste's 20 % is an expense of the order, rounded on the cumulative cost; the bread takes the rest, exactly
    reported = Decimal(o["dReportedCost"])
    assert reported == Decimal(o["dActCost"])
    assert Decimal(str(first)) + Decimal(str(second)) == reported - round_half_up(reported * Decimal("0.2"), 2)
    assert float(o["dActUnitCost"]) == pytest.approx(float(o["dActCost"]) * 0.8 / 400, abs=1e-3)
