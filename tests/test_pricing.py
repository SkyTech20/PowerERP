"""Price resolver v2 and reprice (docs/decisions/0041 section 3, task P2 of wave W2; QA-05).

customer's own list (kind customer) -> tier list (the customer's, else the company's default) -> base price; dated
lines in company time, the overlap rule, the currency of the document, the plan gate (sales.pricing_advanced, Team
and up: Free gets the base price only), the reprice of a draft (never of a posted invoice) and tenant isolation.
"""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import text
from test_capabilities import company_id, set_tier

from powererp import database

PRODUCT = "TUBE-T8"  # sellable and stocked in ENT-01 (the posting takes it out)
START = datetime(2026, 12, 10, 17, 0, tzinfo=UTC)  # noon in Montréal / Toronto


def ok(r, status=200):
    assert r.status_code == status, r.get_json()
    return r.get_json()


def err(r, status=422):
    assert r.status_code == status, r.get_json()
    body = r.get_json()
    return body["error"], body.get("field")


def resolve(c, customer="C01", qty="12", **more):
    query = "&".join(f"{k}={v}" for k, v in {"customer": customer, "item": PRODUCT, "qty": qty, **more}.items())
    return ok(c.get("/api/v1/pricing/resolve?" + query))


def price_list(c, code, kind, lines, status=201, **more):
    body = {"cCode": code, "cDescFR": code, "cKind": kind, "lines": lines, **more}
    return ok(c.post("/api/price-lists", json=body), status)


def qa05_setup(c, override_end="2026-12-15"):
    """QA-05: base 100, tier 95 from 10 units, customer override 90 (to `override_end`); customer C01."""
    ok(c.put(f"/api/products/{PRODUCT}", json={"dPrice1": "100", "dMinPrice": "", "cCurrency": ""}))
    price_list(c, "TIERS", "tier", [{"cProduct": PRODUCT, "dMinQty": "10", "dPrice": "95"}])
    price_list(c, "CUST-C01", "customer", [{"cProduct": PRODUCT, "dPrice": "90", "dEndDate": override_end}])
    body = {
        "cCode": "C01",
        "cName": "Client QA-05",
        "cTaxGroup": "QC",
        "cWarehouse": "ENT-01",
        "cPriceList": "CUST-C01",
        "cTierList": "TIERS",
    }
    ok(c.post("/api/customers", json=body), 201)


def draft(c, customer="C01", qty="12", **more):
    body = {"cCustomer": customer, "lines": [{"cProduct": PRODUCT, "dQty": qty, **more}]}
    return ok(c.post("/api/sales-invoices", json=body), 201)


def reprice(c, no, status=200, **body):
    r = c.post(f"/api/v1/sales-invoices/{no}/reprice", json=body)
    return ok(r, status) if status < 400 else err(r, status)


# ---------------------------------------------------------------- QA-05


def test_qa05_override_then_tier_and_issued_prices_stay(client, clock):
    clock.set(START)
    qa05_setup(client)
    p = resolve(client)
    assert (p["price"], p["source"], p["priceList"]) == ("90.00", "customer_list", "CUST-C01")
    assert p["rule"] == "CUST-C01 #1, ..2026-12-15, min 0" and p["currency"] == "CAD" and p["date"] == "2026-12-10"
    assert resolve(client, qty="5")["price"] == "90.00"  # the override has no minimum

    issued = draft(client)  # 12 units -> 90, then issued (posted)
    [ln] = issued["lines"]
    assert (ln["dPrice"], ln["cPriceSource"], ln["cPriceRule"]) == ("90.00", "customer_list", p["rule"])
    posted = ok(client.post(f"/api/sales-invoices/{issued['iNo']}/post"))
    assert posted["cStatus"] == "posted"
    kept = draft(client)  # a draft of the same day, left as it is

    # the override expires: a new draft gets the tier price, 95
    clock.set(START + timedelta(days=6))  # 2026-12-16
    p = resolve(client)
    assert (p["price"], p["source"], p["rule"]) == ("95.00", "tier_list", "TIERS #1, min 10")
    assert resolve(client, qty="9")["source"] == "base"  # below the tier: the base price
    new = draft(client)
    assert (new["dDate"], new["lines"][0]["dPrice"], new["lines"][0]["cPriceSource"]) == (
        "2026-12-16",
        "95.00",
        "tier_list",
    )
    preview = reprice(client, new["iNo"])  # nothing to change
    assert preview["confirmed"] is False and [x["lChanged"] for x in preview["lines"]] == [False]

    # the draft of the 10th is priced on its own date (the override still valid then): unchanged until repriced
    assert reprice(client, kept["iNo"])["lines"][0]["lChanged"] is False
    ok(
        client.put(
            "/api/price-lists/CUST-C01",
            json={"lines": [{"cProduct": PRODUCT, "dPrice": "90", "dEndDate": "2026-12-09"}]},
        )
    )
    assert ok(client.get(f"/api/sales-invoices/{kept['iNo']}"))["lines"][0]["dPrice"] == "90.00"  # never automatic
    preview = reprice(client, kept["iNo"])
    [line] = preview["lines"]
    assert (line["before"]["dPrice"], line["after"]["dPrice"], line["after"]["cPriceSource"]) == (
        "90.00",
        "95.00",
        "tier_list",
    )
    assert line["lChanged"] is True and preview["dTotalAfter"] != preview["dTotalBefore"]
    assert (
        ok(client.get(f"/api/sales-invoices/{kept['iNo']}"))["lines"][0]["dPrice"] == "90.00"
    )  # a preview saves nothing
    assert reprice(client, kept["iNo"], 422, confirm=True) == ("required", "iVersion")
    assert reprice(client, kept["iNo"], 409, confirm=True, iVersion=99) == ("stale_version", "iVersion")
    done = reprice(client, kept["iNo"], confirm=True, iVersion=preview["iVersion"])
    assert done["confirmed"] is True and done["iVersion"] == preview["iVersion"] + 1
    ln = ok(client.get(f"/api/sales-invoices/{kept['iNo']}"))["lines"][0]
    assert (ln["dPrice"], ln["cPriceSource"], ln["cPriceRule"]) == ("95.00", "tier_list", "TIERS #1, min 10")

    # the issued invoice keeps its price: never repriced, and a later price change does not touch it
    assert reprice(client, issued["iNo"], 409) == ("invalid_state", "cStatus")
    ok(client.put("/api/price-lists/TIERS", json={"lines": [{"cProduct": PRODUCT, "dMinQty": "10", "dPrice": "80"}]}))
    ok(client.put(f"/api/products/{PRODUCT}", json={"dPrice1": "120"}))
    again = ok(client.get(f"/api/sales-invoices/{issued['iNo']}"))
    assert (again["lines"][0]["dPrice"], again["dTotal"]) == ("90.00", posted["dTotal"])
    assert ok(client.get(f"/api/sales-invoices/{kept['iNo']}"))["lines"][0]["dPrice"] == "95.00"  # until repriced


def test_a_saved_draft_keeps_its_price_source_then_reprices(client, clock):
    """The invoice screen's Reprice: it saves the draft (PUT of the whole model, each line's stored price sent
    back) and then confirms the reprice. A price sent back unchanged is not a typed price: it keeps its source and
    rule, so the reprice moves it (and a plain save or a post never turns it into "manual")."""
    clock.set(START)
    qa05_setup(client)
    inv = draft(client)
    ok(
        client.put(
            "/api/price-lists/CUST-C01",
            json={"lines": [{"cProduct": PRODUCT, "dPrice": "90", "dEndDate": "2026-12-09"}]},
        )
    )  # the override has expired on the invoice's date: the resolver now says 95 (tier)
    model = ok(client.get(f"/api/sales-invoices/{inv['iNo']}"))
    saved = ok(client.put(f"/api/sales-invoices/{inv['iNo']}", json=model))
    [ln] = saved["lines"]
    assert (ln["dPrice"], ln["cPriceSource"], ln["cPriceRule"]) == (
        "90.00",
        "customer_list",
        inv["lines"][0]["cPriceRule"],
    )
    done = reprice(client, inv["iNo"], confirm=True, iVersion=saved["iVersion"])
    assert done["lines"][0]["lRepriced"] is True and done["lines"][0]["reason"] == ""
    ln = ok(client.get(f"/api/sales-invoices/{inv['iNo']}"))["lines"][0]
    assert (ln["dPrice"], ln["cPriceSource"], ln["cPriceRule"]) == ("95.00", "tier_list", "TIERS #1, min 10")

    # a price the user changes is still manual, and reprice keeps it
    model = ok(client.get(f"/api/sales-invoices/{inv['iNo']}"))
    model["lines"][0]["dPrice"] = "93"
    saved = ok(client.put(f"/api/sales-invoices/{inv['iNo']}", json=model))
    assert (saved["lines"][0]["cPriceSource"], saved["lines"][0]["cPriceRule"]) == ("manual", "")
    out = reprice(client, inv["iNo"], confirm=True, iVersion=saved["iVersion"])
    assert out["lines"][0]["reason"] == "manual" and out["invoice"]["lines"][0]["dPrice"] == "93.00"

    # a draft posted after the override expired keeps its saved price and source
    other = draft(client)  # priced now (the override expired): tier 95
    ok(client.put("/api/price-lists/TIERS", json={"lines": [{"cProduct": PRODUCT, "dMinQty": "10", "dPrice": "80"}]}))
    posted = ok(client.post(f"/api/sales-invoices/{other['iNo']}/post"))
    assert (posted["lines"][0]["dPrice"], posted["lines"][0]["cPriceSource"]) == ("95.00", "tier_list")


def test_a_new_quantity_or_the_same_price_from_another_rule_refreshes_the_source(client, clock):
    """The stored source and rule are kept only for a line sent back as saved (same quantity too): a new quantity at
    the old unit price is no longer the old rule's price, and a price the resolver now gives through another rule
    takes that rule."""
    clock.set(START)
    qa05_setup(client)
    inv = draft(client)  # 12 units: the customer's override, 90
    no = inv["iNo"]
    assert inv["lines"][0]["cPriceSource"] == "customer_list"
    ok(
        client.put(
            "/api/price-lists/CUST-C01",
            json={"lines": [{"cProduct": PRODUCT, "dPrice": "90", "dEndDate": "2026-12-09"}]},
        )
    )  # the override expired: 12 units are 95 (tier), 20 units too

    # the quantity changed, the unit price sent as it was: not the override's price any more
    model = ok(client.get(f"/api/sales-invoices/{no}"))
    model["lines"][0]["dQty"] = "20"
    saved = ok(client.put(f"/api/sales-invoices/{no}", json=model))
    assert (saved["lines"][0]["dPrice"], saved["lines"][0]["cPriceSource"], saved["lines"][0]["cPriceRule"]) == (
        "90.00",
        "manual",
        "",
    )

    # the tier now gives 90 too: the same price sent back takes the tier's source and rule
    ok(client.put("/api/price-lists/TIERS", json={"lines": [{"cProduct": PRODUCT, "dMinQty": "10", "dPrice": "90"}]}))
    model = ok(client.get(f"/api/sales-invoices/{no}"))
    saved = ok(client.put(f"/api/sales-invoices/{no}", json=model))
    [ln] = saved["lines"]
    assert (ln["dPrice"], ln["cPriceSource"], ln["cPriceRule"]) == ("90.00", "tier_list", "TIERS #1, min 10")


def test_reprice_keeps_manual_prices_unless_listed(client, clock):
    clock.set(START)
    qa05_setup(client)
    inv = draft(client, dPrice="50")
    assert inv["lines"][0]["cPriceSource"] == "manual" and inv["lines"][0]["cPriceRule"] == ""
    out = reprice(client, inv["iNo"], confirm=True, iVersion=inv["iVersion"])
    assert out["lines"][0]["reason"] == "manual" and out["invoice"]["lines"][0]["dPrice"] == "50.00"
    out = reprice(client, inv["iNo"], confirm=True, iVersion=out["iVersion"], lines=[1])
    assert (out["invoice"]["lines"][0]["dPrice"], out["invoice"]["lines"][0]["cPriceSource"]) == (
        "90.00",
        "customer_list",
    )
    assert reprice(client, inv["iNo"], 422, lines=["1"]) == ("invalid_value", "lines")
    credit_no = ok(client.post(f"/api/sales-invoices/{draft(client)['iNo']}/post"))["iNo"]
    cn = ok(client.post(f"/api/sales-invoices/{credit_no}/credit"), 201)
    assert reprice(client, cn["iNo"], 409) == ("invalid_state", "cType")
    assert client.post("/api/v1/sales-invoices/999999/reprice", json={}).status_code == 404


# ---------------------------------------------------------------- the lists: overlap, kinds


def test_overlapping_lines_are_refused(client):
    line = {"cProduct": PRODUCT, "dMinQty": "10", "dPrice": "95"}
    r = client.post(
        "/api/price-lists",
        json={
            "cCode": "OVL",
            "cDescFR": "x",
            "lines": [
                {**line, "dStartDate": "2026-12-01", "dEndDate": "2026-12-15"},
                {"cProduct": PRODUCT, "dPrice": "99"},
                {**line, "dStartDate": "2026-12-15", "dEndDate": "2026-12-31"},  # shares the 15th with line 1
            ],
        },
    )
    assert err(r) == ("price_overlap", "lines") and r.get_json()["detail"].startswith("lines 1, 3:")
    # an open end overlaps everything after its start
    two = [{**line, "dStartDate": "2026-12-01"}, {**line, "dStartDate": "2027-01-01", "dEndDate": "2027-01-31"}]
    assert err(client.post("/api/price-lists", json={"cCode": "OVL", "cDescFR": "x", "lines": two})) == (
        "price_overlap",
        "lines",
    )
    # back to back, or another minimum quantity: accepted, sorted by product, unit, quantity, start
    fine = [
        {**line, "dStartDate": "2026-12-16", "dEndDate": "2026-12-31"},
        {**line, "dStartDate": "2026-12-01", "dEndDate": "2026-12-15"},
        {**line, "dMinQty": "20", "dPrice": "90"},
    ]
    row = price_list(client, "OVL", "tier", fine)
    assert [(ln["dMinQty"], ln["dStartDate"]) for ln in row["lines"]] == [
        ("10", "2026-12-01"),
        ("10", "2026-12-16"),
        ("20", ""),
    ]
    assert row["cCurrency"] == "CAD" and row["cKind"] == "tier"
    bad = [{**line, "dStartDate": "2026-12-15", "dEndDate": "2026-12-01"}]
    assert err(client.put("/api/price-lists/OVL", json={"lines": bad})) == ("invalid_range", "lines")
    assert err(client.put("/api/price-lists/OVL", json={"cCurrency": "dollars"})) == ("invalid_value", "cCurrency")
    assert err(client.put("/api/price-lists/OVL", json={"cKind": "other"})) == ("invalid_choice", "cKind")


def test_kinds_of_lists_and_their_references(client, admin):
    qa05_setup(client)
    # a customer's own list must be of kind customer, its tier list of kind tier
    assert err(client.put("/api/customers/C01", json={"cTierList": "CUST-C01"})) == ("invalid_choice", "cTierList")
    assert err(client.put("/api/customers/C01", json={"cPriceList": "TIERS"})) == ("invalid_choice", "cPriceList")
    assert err(client.put("/api/customers/C01", json={"cTierList": "NOPE"})) == ("unknown_ref", "cTierList")
    # a list in use keeps its kind, and cannot be deleted
    assert err(client.put("/api/price-lists/TIERS", json={"cKind": "customer"})) == ("invalid_choice", "cKind")
    assert err(client.put("/api/price-lists/CUST-C01", json={"cKind": "tier"})) == ("invalid_choice", "cKind")
    assert client.delete("/api/price-lists/TIERS").status_code == 409
    assert ok(client.get("/api/price-lists/TIERS"))["customers"] == ["C01"]
    # the lookups: own lists and tier lists apart
    own = {x["code"] for x in ok(client.get("/api/lookups/price_lists"))}
    tiers = {x["code"] for x in ok(client.get("/api/lookups/tier_lists"))}
    assert "CUST-C01" in own and "TIERS" not in own and tiers == {"TIERS"}
    # the company's default tier list: for the customers without one
    ok(client.put("/api/customers/C01", json={"cTierList": ""}))
    assert resolve(client, qty="12", date="2027-01-05")["source"] == "base"
    profile = ok(admin.get("/api/company"))
    assert err(admin.put("/api/admin/company", json={**profile, "cDefaultTierList": "CUST-C01"})) == (
        "invalid_choice",
        "cDefaultTierList",
    )
    assert err(admin.put("/api/admin/company", json={**profile, "cDefaultTierList": "NOPE"})) == (
        "unknown_ref",
        "cDefaultTierList",
    )
    assert (
        ok(admin.put("/api/admin/company", json={**profile, "cDefaultTierList": "tiers"}))["cDefaultTierList"]
        == "TIERS"
    )
    p = resolve(client, qty="12", date="2027-01-05")
    assert (p["price"], p["source"]) == ("95.00", "tier_list")
    assert client.delete("/api/price-lists/TIERS").status_code == 409  # the company uses it


# ---------------------------------------------------------------- dates in company time


def _zone_of_company():
    with database.engine.connect() as con:
        name = con.execute(text("SELECT timezone FROM companies WHERE id = :c"), {"c": company_id()}).scalar()
    return ZoneInfo(name or "America/Toronto")


def test_dated_edges_at_midnight_in_company_time(client, clock):
    qa05_setup(client, override_end="2026-12-15")
    ok(
        client.put(
            "/api/price-lists/TIERS",
            json={"lines": [{"cProduct": PRODUCT, "dPrice": "95", "dStartDate": "2026-12-20"}]},
        )
    )
    ok(client.put("/api/customers/C01", json={"cPriceList": "CUST-C01"}))
    zone = _zone_of_company()
    midnight_16 = datetime(2026, 12, 16, tzinfo=zone)
    clock.set(midnight_16 - timedelta(minutes=1))  # 23:59 on the 15th, company time: the last minute of the override
    assert (resolve(client)["source"], resolve(client)["date"]) == ("customer_list", "2026-12-15")
    clock.set(midnight_16)  # 00:00 on the 16th
    p = resolve(client)
    assert (p["source"], p["price"], p["date"]) == ("base", "100.00", "2026-12-16")
    midnight_20 = datetime(2026, 12, 20, tzinfo=zone)
    clock.set(midnight_20 - timedelta(seconds=1))
    assert resolve(client)["source"] == "base"  # the tier line starts on the 20th
    clock.set(midnight_20)
    assert resolve(client)["source"] == "tier_list"
    # the same instant in another company time zone is another day (UTC 03:00 on the 20th: the 19th in Vancouver)
    with database.engine.begin() as con:
        con.execute(text("UPDATE companies SET timezone = 'America/Vancouver' WHERE id = :c"), {"c": company_id()})
        con.execute(text("UPDATE branches SET timezone = NULL WHERE company_id = :c"), {"c": company_id()})
    clock.set(datetime(2026, 12, 20, 3, 0, tzinfo=UTC))
    p = resolve(client)
    assert (p["date"], p["source"]) == ("2026-12-19", "base")
    clock.set(datetime(2026, 12, 20, 8, 0, tzinfo=UTC))  # 00:00 in Vancouver
    assert resolve(client)["source"] == "tier_list"
    # an explicit document date wins over the clock
    assert resolve(client, date="2026-12-15")["source"] == "customer_list"


# ---------------------------------------------------------------- currency


def test_a_list_in_another_currency_does_not_apply(client, clock):
    clock.set(START)
    qa05_setup(client)
    body = {"cCode": "C02", "cName": "US buyer", "cTaxGroup": "QC", "cWarehouse": "ENT-01", "cCurrency": "USD"}
    ok(client.post("/api/customers", json={**body, "cPriceList": "CUST-C01", "cTierList": "TIERS"}), 201)
    # the CAD lists do not price a USD document, and the base price is in CAD: no price
    p = resolve(client, customer="C02")
    assert (p["price"], p["noPrice"], p["warnings"], p["currency"]) == ("", True, ["no_price_in_currency"], "USD")
    # asked in CAD (a CAD document for that customer), the CAD lists apply
    assert resolve(client, customer="C02", currency="CAD")["price"] == "90.00"
    assert err(client.get(f"/api/v1/pricing/resolve?item={PRODUCT}&currency=CA1")) == ("invalid_value", "currency")
    # an invoice of C02 needs a typed price; the preview only warns
    r = client.post("/api/sales-invoices", json={"cCustomer": "C02", "lines": [{"cProduct": PRODUCT, "dQty": "12"}]})
    assert err(r) == ("required", "lines") and r.get_json()["detail"] == "line 1: dPrice"
    calc = ok(
        client.post(
            "/api/sales-invoices/calc", json={"cCustomer": "C02", "lines": [{"cProduct": PRODUCT, "dQty": "12"}]}
        )
    )
    assert calc["warnings"] == ["line 1: no_price_in_currency"] and calc["lines"][0]["dPrice"] == ""
    inv = draft(client, customer="C02", dPrice="70")
    assert (inv["cCurrency"], inv["lines"][0]["cPriceSource"]) == ("USD", "manual")
    # a USD tier list prices it; reprice keeps the typed price unless asked
    price_list(client, "TIERS-USD", "tier", [{"cProduct": PRODUCT, "dMinQty": "10", "dPrice": "75"}], cCurrency="usd")
    ok(client.put("/api/customers/C02", json={"cTierList": "TIERS-USD"}))
    p = resolve(client, customer="C02")
    assert (p["price"], p["source"], p["currency"]) == ("75.00", "tier_list", "USD")
    out = reprice(client, inv["iNo"], confirm=True, iVersion=inv["iVersion"], lines=[1])
    assert out["invoice"]["lines"][0]["dPrice"] == "75.00"


def test_two_lines_saved_before_the_overlap_check_are_ambiguous(client, clock):
    clock.set(START)
    qa05_setup(client)
    with database.engine.begin() as con:  # a copy of the TIERS line, as data saved before the check would be
        cols = [
            r[0]
            for r in con.execute(
                text(
                    "SELECT column_name FROM information_schema.columns WHERE table_name = 'price_lists_lines' "
                    "AND table_schema = current_schema() AND column_name <> 'id' AND is_generated = 'NEVER'"
                )
            )
        ]
        names = ", ".join(cols)
        con.execute(
            text(
                f"INSERT INTO price_lists_lines ({names}) SELECT {names} FROM price_lists_lines WHERE parent_id = "
                "(SELECT id FROM price_lists WHERE code = 'TIERS' AND company_id = :c)"
            ),
            {"c": company_id()},
        )
    ok(client.put("/api/customers/C01", json={"cPriceList": ""}))
    r = client.get(f"/api/v1/pricing/resolve?customer=C01&item={PRODUCT}&qty=12")
    assert err(r) == ("ambiguous_price", "product") and r.get_json()["detail"] == f"TIERS #1, #2: {PRODUCT}"


# ---------------------------------------------------------------- plan gate (SaaS)


def test_free_gets_the_base_price_team_the_lists(admin, clock, monkeypatch):
    clock.set(START)
    qa05_setup(admin)
    no = draft(admin)["iNo"]
    monkeypatch.setenv("ERP_TENANCY", "saas")  # the demo company is on Free (migration 0052)
    p = resolve(admin)
    assert (p["price"], p["source"], p["rule"]) == ("100.00", "base", f"{PRODUCT}: base")  # base price always
    assert ok(admin.get(f"/api/pricing?customer=C01&product={PRODUCT}&qty=12"))["cPriceSource"] == "base"
    assert draft(admin)["lines"][0]["dPrice"] == "100.00"
    r = admin.post(f"/api/v1/sales-invoices/{no}/reprice", json={})
    assert err(r, 403) == ("upgrade_required", "sales.pricing_advanced")
    assert err(admin.get("/api/price-lists"), 403) == ("upgrade_required", "sales.pricing_advanced")
    set_tier("TEAM")
    assert resolve(admin)["price"] == "90.00"
    assert reprice(admin, no)["lines"][0]["after"]["dPrice"] == "90.00"
    assert admin.get("/api/price-lists").status_code == 200


# ---------------------------------------------------------------- isolation


def test_tenant_b_never_sees_the_lists_or_invoices_of_a(client, tenants, admin_b, clock):
    clock.set(START)
    qa05_setup(client)
    nos = [draft(client)["iNo"] for _ in range(6)]
    assert admin_b.get("/api/price-lists/CUST-C01").status_code == 404
    assert "TIERS" not in {x["code"] for x in admin_b.get("/api/lookups/tier_lists").get_json()}
    r = admin_b.get(f"/api/v1/pricing/resolve?customer=C01&item={PRODUCT}&qty=12")
    assert err(r) == ("unknown_ref", "customer")
    p = ok(admin_b.get(f"/api/v1/pricing/resolve?item={PRODUCT}&qty=12"))
    assert p["source"] == "base" and p["price"] != "90.00"  # B's own product, not A's lists
    assert admin_b.post(f"/api/v1/sales-invoices/{max(nos) + 1000}/reprice", json={}).status_code == 404
    with database.engine.connect() as con:
        b_has = con.execute(
            text("SELECT count(*) FROM sales_invoices WHERE company_id = :c AND no = :n"),
            {"c": tenants.b.company_id, "n": max(nos)},
        ).scalar()
    if not b_has:
        assert admin_b.post(f"/api/v1/sales-invoices/{max(nos)}/reprice", json={}).status_code == 404
