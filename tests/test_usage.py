"""The usage meters and count limits of a company (docs/decisions/0040 §6, task T5).

QA-26  Free limits: 100 active contacts, 10 quotes (the consume API), 5 issued invoices; the next one is 409
       quota_exhausted / limit_reached with the upgrade guidance (detail.plans); the month resets, the contacts stay.
QA-27  One invoice left on the meter, two issued at the same time: one is posted, the other stays a draft (409).
QA-31  (the meter) the last AI runs reserved at the same time: one gets it, the balance never goes negative; a replay
       of a consumed request charges nothing; a stale reservation comes back.
QA-48  (the buckets) Team with 80 runs used, upgraded to Business: 420 left, + a pack of 100 = 520; at the reset 500,
       the pack is not renewed.
"""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta

import pytest
from conftest import ADMIN_PASSWORD
from sqlalchemy import text

from powererp import database
from powererp.container import container_of
from powererp.core import tenant
from powererp.core.errors import AppError

DAY = "2026-12-10"
NOW = "2026-12-10T15:00:00+00:00"  # Toronto: the month runs from 2026-12-01T05:00Z to 2027-01-01T05:00Z
RESET = "2027-01-01T05:00:00Z"


def company_id():
    with database.unit_of_work():
        return tenant.current().company_id


def usage(app):
    return container_of(app).get("usage")


def call(app, cid, method, *args, **kw):
    """A call of the usage service in a transaction of its own, for the company (as a request would)."""
    with database.unit_of_work(), tenant.use(cid):
        return getattr(usage(app), method)(cid, *args, **kw)


def refused(app, cid, method, *args):
    with pytest.raises(AppError) as err:
        call(app, cid, method, *args)
    return err.value


def buckets(cid, meter):
    with database.engine.connect() as con:
        return [
            dict(r._mapping)
            for r in con.execute(
                text(
                    "SELECT source, allowance, used, reserved, period_start, period_end FROM usage_buckets "
                    "WHERE company_id = :c AND meter = :m ORDER BY id"
                ),
                {"c": cid, "m": meter},
            )
        ]


def signed_in(app):
    c = app.test_client()
    assert c.post("/api/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD}).status_code == 200
    return c


def draft(c, product="TUBE-T8"):
    r = c.post(
        "/api/sales-invoices",
        json={"cCustomer": "HOTEL-LAURIER", "dDate": DAY, "lines": [{"cProduct": product, "dQty": "1"}]},
    )
    assert r.status_code == 201, r.get_json()
    return r.get_json()["iNo"]


def status_of(c, no):
    return c.get(f"/api/sales-invoices/{no}").get_json()["cStatus"]


# ---------------------------------------------------------------- single tenancy: nothing changes


def test_single_tenancy_meters_nothing(app, admin, clock):
    clock.set(NOW)
    cid = company_id()
    assert call(app, cid, "consume", "quotes", "q-1") is None
    assert call(app, cid, "check_limit", "contacts", 10_000) is None
    for _ in range(7):
        no = draft(admin)
        assert admin.post(f"/api/sales-invoices/{no}/post").status_code == 200
    assert buckets(cid, "invoices") == []
    r = admin.get("/api/account/usage")
    assert r.status_code == 200 and r.get_json()["usage"] == {} and r.get_json()["buckets"] == []


# ---------------------------------------------------------------- QA-26: the Free limits


def test_qa26_free_quotes_invoices_and_the_monthly_reset(app, admin, clock, plan_tier):
    clock.set(NOW)
    cid = company_id()
    plan_tier.publish("TEAM")
    plan_tier(cid, "FREE")
    for i in range(10):
        assert call(app, cid, "consume", "quotes", f"quote-root-{i}")["charged"] is True
    assert call(app, cid, "consume", "quotes", "quote-root-3")["charged"] is False  # a revision never counts
    err = refused(app, cid, "consume", "quotes", "quote-root-10")
    assert (err.code, err.field, err.status) == ("quota_exhausted", "quotes", 409)
    assert err.to_dict()["detail"] == {"meter": "quotes", "limit": 10, "used": 10, "resetsAt": RESET, "plans": ["TEAM"]}

    posted = []
    for _ in range(5):
        no = draft(admin)
        r = admin.post(f"/api/sales-invoices/{no}/post")
        assert r.status_code == 200, r.get_json()
        posted.append(no)
    sixth = draft(admin)  # a draft is never counted
    r = admin.post(f"/api/sales-invoices/{sixth}/post")
    assert r.status_code == 409
    body = r.get_json()
    assert (body["error"], body["field"]) == ("quota_exhausted", "invoices")
    assert body["detail"] == {"meter": "invoices", "limit": 5, "used": 5, "resetsAt": RESET, "plans": ["TEAM"]}
    assert status_of(admin, sixth) == "draft"
    # a credit note is not an issued invoice: it posts
    r = admin.post(f"/api/sales-invoices/{posted[0]}/credit")
    assert r.status_code == 201, r.get_json()
    r = admin.post(f"/api/sales-invoices/{r.get_json()['iNo']}/post")
    assert r.status_code == 200, r.get_json()

    summary = admin.get("/api/account/usage").get_json()["usage"]
    assert summary["invoices"] == {
        "allowance": 5,
        "used": 5,
        "reserved": 0,
        "remaining": 0,
        "resetsAt": RESET,
        "warning": True,
    }
    assert summary["quotes"]["remaining"] == 0 and summary["ai_runs"]["allowance"] == 3

    # the next month: everything is back, in new buckets
    clock.set("2027-01-01T05:00:00+00:00")
    assert call(app, cid, "consume", "quotes", "quote-root-10")["charged"] is True
    r = admin.post(f"/api/sales-invoices/{sixth}/post")
    assert r.status_code == 200, r.get_json()
    assert [(b["used"], b["period_start"]) for b in buckets(cid, "invoices")] == [
        (5, datetime(2026, 12, 1, 5, tzinfo=UTC)),
        (1, datetime(2027, 1, 1, 5, tzinfo=UTC)),
    ]


def test_qa26_free_100_active_contacts_and_they_persist(app, admin, clock, plan_tier):
    clock.set(NOW)
    cid = company_id()
    plan_tier.publish("TEAM")
    plan_tier(cid, "FREE")
    used = admin.get("/api/account/usage").get_json()["limits"]["contacts"]["used"]
    assert used < 100
    contacts = [{"cName": f"Contact {i}", "cEmail": f"c{i}@zqx-usage.ca"} for i in range(100 - used)]
    r = admin.post("/api/customers", json={"cCode": "ZQX-BIG", "cName": "Big customer", "contacts": contacts})
    assert r.status_code == 201, r.get_json()
    assert admin.get("/api/account/usage").get_json()["limits"]["contacts"] == {"limit": 100, "used": 100}

    one = {"cCode": "ZQX-ONE", "cName": "One more", "contacts": [{"cName": "Extra", "cEmail": "x@zqx-usage.ca"}]}
    r = admin.post("/api/customers", json=one)
    assert r.status_code == 409
    assert r.get_json() == {
        "error": "limit_reached",
        "field": "contacts",
        "detail": {"limit": 100, "used": 100, "plans": ["TEAM"]},
    }
    # a prospect (a lead with no customer) is a contact too
    r = admin.post("/api/v1/crm/leads", json={"cName": "A prospect"})
    assert (r.status_code, r.get_json()["error"]) == (409, "limit_reached")
    # reads and exports stay open; a customer without a contact counts 1 (the customer itself: client answer)
    assert admin.get("/api/customers").status_code == 200
    r = admin.post("/api/customers", json={"cCode": "ZQX-NONE", "cName": "No contact"})
    assert (r.status_code, r.get_json()["error"]) == (409, "limit_reached")

    # the month changes: the contacts are a count, not a meter
    clock.set("2027-01-02T12:00:00+00:00")
    assert admin.post("/api/customers", json=one).status_code == 409
    # archiving a customer frees its contacts' places
    assert admin.put("/api/customers/ZQX-BIG", json={"cStatus": "archived"}).status_code == 200
    assert admin.post("/api/customers", json=one).status_code == 201
    assert admin.post("/api/v1/crm/leads", json={"cName": "A prospect"}).status_code == 201

    def counted():
        return admin.get("/api/account/usage").get_json()["limits"]["contacts"]["used"]

    # a customer without a contact counts 1; its first contact adds nothing, the second one more
    before = counted()
    assert admin.post("/api/customers", json={"cCode": "ZQX-NONE", "cName": "No contact"}).status_code == 201
    assert counted() == before + 1
    first = [{"cName": "New", "cEmail": "n@zqx-usage.ca"}]
    assert admin.put("/api/customers/ZQX-NONE", json={"contacts": first}).status_code == 200
    assert counted() == before + 1
    second = [*first, {"cName": "Other", "cEmail": "o@zqx-usage.ca"}]
    assert admin.put("/api/customers/ZQX-NONE", json={"contacts": second}).status_code == 200
    assert counted() == before + 2


def test_a_lead_that_becomes_a_prospect_again_is_checked_against_the_contacts_limit(app, admin, clock, plan_tier):
    """Not only create: clearing the customer of an open lead and restoring a lost prospect add one contact."""
    clock.set(NOW)
    cid = company_id()
    plan_tier.publish("TEAM")
    plan_tier(cid, "FREE")
    crm = "/api/v1/crm"
    assert admin.post(f"{crm}/lost-reasons", json={"cCode": "ZQXLOST", "cDescFR": "Perdu"}).status_code == 201
    r = admin.post(f"{crm}/leads", json={"cName": "Lost prospect"})
    assert r.status_code == 201, r.get_json()
    lost = r.get_json()["iNo"]
    assert admin.post(f"{crm}/leads/{lost}/lose", json={"cLostReason": "ZQXLOST"}).status_code == 200
    r = admin.post(f"{crm}/leads", json={"cName": "Known customer", "cCustomer": "HOTEL-LAURIER"})
    assert r.status_code == 201, r.get_json()
    known = r.get_json()["iNo"]

    used = admin.get("/api/account/usage").get_json()["limits"]["contacts"]["used"]
    contacts = [{"cName": f"Contact {i}", "cEmail": f"p{i}@zqx-usage.ca"} for i in range(100 - used)]
    assert (
        admin.post("/api/customers", json={"cCode": "ZQX-FULL", "cName": "Full", "contacts": contacts}).status_code
        == 201
    )
    assert admin.get("/api/account/usage").get_json()["limits"]["contacts"]["used"] == 100

    r = admin.put(f"{crm}/leads/{known}", json={"cCustomer": ""})
    assert (r.status_code, r.get_json()["error"], r.get_json()["field"]) == (409, "limit_reached", "contacts")
    r = admin.post(f"{crm}/leads/{lost}/restore")
    assert (r.status_code, r.get_json()["error"], r.get_json()["field"]) == (409, "limit_reached", "contacts")
    # a change that keeps the lead out of the count stays open
    assert admin.put(f"{crm}/leads/{known}", json={"cName": "Renamed"}).status_code == 200
    assert admin.get("/api/account/usage").get_json()["limits"]["contacts"]["used"] == 100

    # one place freed: the restore goes through
    assert admin.put("/api/customers/ZQX-FULL", json={"cStatus": "archived"}).status_code == 200
    assert admin.post(f"{crm}/leads/{lost}/restore").status_code == 200
    assert admin.put(f"{crm}/leads/{known}", json={"cCustomer": ""}).status_code == 200


# ---------------------------------------------------------------- QA-27: two issues of the last invoice


def test_qa27_two_issues_of_the_last_invoice_one_stays_a_draft(app, admin, clock, plan_tier):
    clock.set(NOW)
    cid = company_id()
    clients = [signed_in(app), signed_in(app)]  # signed in before the switch to SaaS
    plan_tier(cid, "FREE")
    for _ in range(4):
        assert admin.post(f"/api/sales-invoices/{draft(admin)}/post").status_code == 200
    nos = [draft(admin), draft(admin)]
    barrier = threading.Barrier(2)
    answers: dict[int, object] = {}

    def post(i):
        barrier.wait()
        answers[i] = clients[i].post(f"/api/sales-invoices/{nos[i]}/post")

    threads = [threading.Thread(target=post, args=(i,)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    codes = sorted(answers[i].status_code for i in range(2))
    assert codes == [200, 409], [answers[i].get_json() for i in range(2)]
    lost = next(i for i in range(2) if answers[i].status_code == 409)
    assert answers[lost].get_json()["error"] == "quota_exhausted"
    assert status_of(admin, nos[lost]) == "draft" and status_of(admin, nos[1 - lost]) == "posted"
    assert [(b["allowance"], b["used"], b["reserved"]) for b in buckets(cid, "invoices")] == [(5, 5, 0)]


# ---------------------------------------------------------------- QA-31: the run meter


def test_qa31_the_last_runs_at_the_same_time_never_go_negative(app, clock, plan_tier):
    clock.set(NOW)
    cid = company_id()
    plan_tier(cid, "FREE")  # 3 runs a month
    assert call(app, cid, "reserve", "ai_runs", "run-1")["state"] == "reserved"
    assert call(app, cid, "finalize", "ai_runs", "run-1", "result-1")["state"] == "consumed"
    assert call(app, cid, "reserve", "ai_runs", "run-2")["charged"] is True
    # one run left, three requests at once: one gets it
    barrier = threading.Barrier(3)
    outcome: dict[str, str] = {}

    def reserve(rid):
        barrier.wait()
        try:
            outcome[rid] = call(app, cid, "reserve", "ai_runs", rid)["state"]
        except AppError as e:
            outcome[rid] = e.code

    threads = [threading.Thread(target=reserve, args=(f"run-{i}",)) for i in (3, 4, 5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert sorted(outcome.values()) == ["quota_exhausted", "quota_exhausted", "reserved"], outcome
    [b] = buckets(cid, "ai_runs")
    assert (b["allowance"], b["used"], b["reserved"]) == (3, 1, 2)

    # a replay of a consumed request charges nothing and answers the stored result
    again = call(app, cid, "reserve", "ai_runs", "run-1")
    assert (again["state"], again["charged"], again["resultRef"]) == ("consumed", False, "result-1")
    assert call(app, cid, "finalize", "ai_runs", "run-1", "other")["resultRef"] == "result-1"
    # a release gives the unit back; a released request can be reserved again
    assert call(app, cid, "release", "ai_runs", "run-2")["state"] == "released"
    assert refused(app, cid, "finalize", "ai_runs", "run-2").code == "not_reserved"
    assert call(app, cid, "reserve", "ai_runs", "run-2")["state"] == "reserved"
    # a reservation left open more than 15 minutes is released by the job
    clock.advance(minutes=16)
    assert container_of(app).get("jobs").run("usage.release_stale") == 2
    [b] = buckets(cid, "ai_runs")
    assert (b["used"], b["reserved"]) == (1, 0)
    with database.engine.connect() as con:
        states = dict(
            con.execute(text("SELECT request_id, state FROM usage_events WHERE company_id = :c"), {"c": cid}).all()
        )
    assert states == {
        "run-1": "consumed",
        "run-2": "released",
        **{r: "released" for r, s in outcome.items() if s == "reserved"},
    }


def test_the_80_percent_warning_is_written_once_in_the_outbox(app, admin, clock, plan_tier):
    clock.set(NOW)
    cid = company_id()
    plan_tier(cid, "FREE")
    for i in range(9):
        call(app, cid, "consume", "quotes", f"q-{i}")
    with database.engine.connect() as con:
        rows = con.execute(
            text("SELECT payload FROM outbox_events WHERE company_id = :c AND type = 'usage.warning'"), {"c": cid}
        ).all()
    assert [r.payload for r in rows] == [
        {"meter": "quotes", "allowance": "10", "used": "8", "remaining": "2", "resetsAt": RESET}
    ]
    assert admin.get("/api/account/usage?meter=quotes").get_json()["usage"]["quotes"]["warning"] is True


# ---------------------------------------------------------------- QA-48: the buckets of an upgrade and a pack


def _purchase(cid):
    with database.engine.begin() as con:
        plan = con.execute(text("SELECT id FROM plans WHERE code = 'TEAM'")).scalar()
        price = con.execute(
            text(
                "INSERT INTO plan_prices (plan_id, interval_unit, interval_count, amount, purpose, billing) "
                "VALUES (:p, NULL, NULL, 29, 'run_pack', 'one_time') RETURNING id"
            ),
            {"p": plan},
        ).scalar()
        return con.execute(
            text(
                "INSERT INTO purchases (company_id, plan_price_id, purpose, quantity, amount, status, paid_at) "
                "VALUES (:c, :p, 'run_pack', 1, 29, 'paid', now()) RETURNING id"
            ),
            {"c": cid, "p": price},
        ).scalar()


def _use_runs(cid, n):
    with database.engine.begin() as con:
        con.execute(
            text("UPDATE usage_buckets SET used = :n WHERE company_id = :c AND meter = 'ai_runs' AND source = 'paid'"),
            {"n": n, "c": cid},
        )


def test_qa48_upgrade_carries_the_runs_used_and_a_pack_ends_at_the_reset(app, admin, clock, plan_tier):
    clock.set("2026-12-15T05:00:00+00:00")
    cid = company_id()
    plan_tier(cid, "TEAM", anchor=datetime(2026, 12, 15, 5, tzinfo=UTC))
    assert call(app, cid, "summary")["ai_runs"]["allowance"] == 100
    _use_runs(cid, 80)
    clock.set("2026-12-20T14:00:00+00:00")
    plan_tier(cid, "BUSINESS", anchor=datetime(2026, 12, 20, 14, tzinfo=UTC))  # a new anchor: the upgrade's day
    runs = call(app, cid, "summary")["ai_runs"]
    assert (runs["allowance"], runs["used"], runs["remaining"]) == (500, 80, 420)
    assert runs["resetsAt"] == "2027-01-20T14:00:00Z" and "quotes" not in call(app, cid, "summary")

    purchase = _purchase(cid)
    pack = call(app, cid, "open_pack", purchase)
    assert call(app, cid, "open_pack", purchase)["id"] == pack["id"]  # once per purchase
    runs = call(app, cid, "summary")["ai_runs"]
    assert (runs["allowance"], runs["remaining"]) == (600, 520)
    assert runs["packs"] == [{"allowance": 100, "used": 0, "reserved": 0, "expiresAt": "2027-01-20T14:00:00Z"}]
    # the included runs are used first, then the pack
    call(app, cid, "reserve", "ai_runs", "run-a")
    rows = buckets(cid, "ai_runs")
    [included] = [b for b in rows if b["source"] == "paid" and b["allowance"] == 500]
    [pack_bucket] = [b for b in rows if b["source"] == "pack"]
    assert (included["used"], included["reserved"], pack_bucket["reserved"]) == (80, 1, 0)
    body = admin.get("/api/account/usage?meter=ai_runs").get_json()
    assert [(b["source"], b["allowance"], b["used"], b["reserved"]) for b in body["buckets"]] == [
        ("paid", 500, 80, 1),
        ("pack", 100, 0, 0),
    ]
    assert [(e["requestId"], e["state"]) for e in body["events"]] == [("run-a", "reserved")]

    # the reset: 500 again, the pack is not renewed
    clock.set("2027-01-20T14:00:00+00:00")
    runs = call(app, cid, "summary")["ai_runs"]
    assert (runs["allowance"], runs["used"], runs["remaining"], runs["packs"]) == (500, 0, 500, [])


def test_an_upgrade_on_the_same_anchor_raises_the_allowance_of_the_bucket(app, clock, plan_tier):
    clock.set("2026-12-20T00:00:00+00:00")
    cid = company_id()
    anchor = datetime(2026, 12, 15, 5, tzinfo=UTC)
    plan_tier(cid, "TEAM", anchor=anchor)
    call(app, cid, "summary")
    _use_runs(cid, 80)
    plan_tier(cid, "BUSINESS", anchor=anchor)
    runs = call(app, cid, "summary")["ai_runs"]
    assert (runs["allowance"], runs["remaining"]) == (500, 420)
    assert len(buckets(cid, "ai_runs")) == 1


def test_a_trial_has_its_own_runs_and_the_free_bucket_of_the_month_is_kept(app, clock, plan_tier):
    clock.set(NOW)
    cid = company_id()
    plan_tier(cid, "FREE")
    call(app, cid, "reserve", "ai_runs", "free-1")
    call(app, cid, "finalize", "ai_runs", "free-1")
    plan_tier(cid, "BUSINESS", trial=True)
    runs = call(app, cid, "summary")["ai_runs"]
    assert (runs["allowance"], runs["used"]) == (30, 0)
    call(app, cid, "reserve", "ai_runs", "trial-1")
    clock.advance(days=5)
    plan_tier(cid, "FREE")  # the trial ends in the same month: one Free run used, two left
    runs = call(app, cid, "summary")["ai_runs"]
    assert (runs["allowance"], runs["used"], runs["remaining"]) == (3, 1, 2)


def test_the_usage_route(admin, clock, plan_tier):
    clock.set(NOW)
    cid = company_id()
    plan_tier(cid, "FREE")
    r = admin.get("/api/account/usage?meter=nope")
    assert r.status_code == 422 and r.get_json() == {"error": "invalid_choice", "field": "meter"}
    body = admin.get("/api/account/usage").get_json()
    assert set(body["usage"]) == {"quotes", "invoices", "ai_runs"}
    assert body["usage"]["ai_runs"] == {
        "allowance": 3,
        "used": 0,
        "reserved": 0,
        "remaining": 3,
        "resetsAt": RESET,
        "warning": False,
        "packs": [],
    }
    assert body["limits"]["contacts"]["limit"] == 100 and body["events"] == [] and body["total"] == 0
    assert {b["meter"] for b in body["buckets"]} == {"quotes", "invoices", "ai_runs"}
    assert all(b["periodStart"] == "2026-12-01T05:00:00Z" for b in body["buckets"])


def test_a_stale_reservation_younger_than_15_minutes_stays(app, clock, plan_tier):
    clock.set(NOW)
    cid = company_id()
    plan_tier(cid, "FREE")
    call(app, cid, "reserve", "ai_runs", "fresh")
    clock.advance(minutes=14)
    assert container_of(app).get("jobs").run("usage.release_stale") == 0
    assert buckets(cid, "ai_runs")[0]["reserved"] == 1
    assert datetime.fromisoformat(NOW) + timedelta(minutes=14) == clock.now()
