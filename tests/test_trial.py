"""The Business trial, the seats and the inactivity purge clock (docs/decisions/0040 sections 4, 5 and 8).

QA-28: the owner of a Free company starts the trial (a second start: 409, one trial); the clock moves past days 7,
23, 28 and 30 with two seats: each notice is sent once, Free comes back, the extra seat is suspended (cannot sign in)
and the owner keeps the account area; the owner then chooses who keeps the seat. The read / export mode of the
non-Free features (writes stop, open orders readable) is decided by the capability service: its test runs once
powererp/core/capabilities.py exists (task T4).
QA-45 (subscription side): the Free AI run left before the trial is left after it.
Also: ERP_TENANCY=single sees none of it; the purge clock of 0040 §8 (no login for inactive_purge_days, notices 30 / 7).
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from email import message_from_string
from email.policy import default as email_policy
from pathlib import Path

import pytest
from conftest import give_seats, new_po
from sqlalchemy import text
from test_plans import make_operator
from werkzeug.security import generate_password_hash

from powererp import database
from powererp.container import container_of
from powererp.core import mail as mail_core
from powererp.core import platform_settings

START = datetime(2027, 1, 4, 15, 0, tzinfo=UTC)
MEMBER = "luc"
MEMBER_EMAIL = "luc@example.com"
MEMBER_PASSWORD = "Member-pw-123"
OWNER_EMAIL = "owner@example.com"


def _one(sql: str, **params):
    with database.engine.begin() as con:  # also an INSERT ... RETURNING
        return con.execute(text(sql), params).scalar()


def _rows(sql: str, **params) -> list[tuple]:
    with database.engine.connect() as con:
        return [tuple(r) for r in con.execute(text(sql), params).all()]


def _exec(sql: str, **params) -> None:
    with database.engine.begin() as con:
        con.execute(text(sql), params)


def _business_plan() -> int:
    """The trial plan: BUSINESS (seeded by task T3 when it is there; else made here) with a published version."""
    _exec(
        "INSERT INTO plans (code, name_en, name_fr, public, active, sort, kind, tier_rank, self_service, trial_days, "
        "trial_eligible) SELECT 'BUSINESS', 'Business', 'Opérations', true, true, 20, 'tier', 2, true, 30, true "
        "WHERE NOT EXISTS (SELECT 1 FROM plans WHERE code = 'BUSINESS')"
    )
    plan = int(_one("SELECT id FROM plans WHERE code = 'BUSINESS'"))
    _exec(
        "INSERT INTO plan_versions (plan_id, version, status, effective_from, published_at) "
        "SELECT :p, coalesce(max(version), 0) + 1, 'published', now(), now() FROM plan_versions WHERE plan_id = :p "
        "HAVING NOT bool_or(status = 'published') OR count(*) = 0",
        p=plan,
    )
    return plan


class World:
    account: int
    company: int
    owner: int
    member: int


@pytest.fixture
def world(app, admin) -> World:
    """Account A of the demo: its owner `admin` (with an e-mail) and a member with a seat in company A1, both signed
    in before the switch to SaaS (there the login is by verified e-mail); the Business plan with its version."""
    w = World()
    w.account = int(_one("SELECT min(id) FROM accounts"))
    w.company = int(_one("SELECT min(id) FROM companies WHERE account_id = :a", a=w.account))
    w.owner = int(_one("SELECT id FROM users WHERE username = 'admin'"))
    assert (
        _one(
            "SELECT u.id FROM users u JOIN roles r ON r.id = u.role_id WHERE u.account_id = :a AND r.is_admin "
            "AND u.active AND u.deleted_at IS NULL ORDER BY u.id LIMIT 1",
            a=w.account,
        )
        == w.owner
    ), "the owner of the account is its oldest administrator"
    _exec("UPDATE users SET email = :e, email_verified_at = now() WHERE id = :u", e=OWNER_EMAIL, u=w.owner)
    role = int(_one("SELECT id FROM roles WHERE account_id = :a AND NOT is_admin ORDER BY id LIMIT 1", a=w.account))
    w.member = int(
        _one(
            "INSERT INTO users (account_id, username, name, email, role_id, lang, active, password_hash, "
            "all_companies, email_verified_at, last_login) VALUES (:a, :n, 'Luc Gagnon', :e, :r, 'fr', true, :h, false, "
            "now(), :last) RETURNING id",
            a=w.account,
            n=MEMBER,
            e=MEMBER_EMAIL,
            r=role,
            h=generate_password_hash(MEMBER_PASSWORD),
            last=START - timedelta(days=1),
        )
    )
    _exec(
        "INSERT INTO user_companies (account_id, user_id, company_id, all_branches) VALUES (:a, :u, :c, true)",
        a=w.account,
        u=w.member,
        c=w.company,
    )
    _business_plan()
    return w


@pytest.fixture
def mails(app, monkeypatch, tmp_path) -> Path:
    """The account mails written as .eml files in a folder (the development sender), also in SaaS mode."""
    monkeypatch.setattr(mail_core, "file_dir", lambda: tmp_path)
    return tmp_path


def sent(folder: Path, template_subject: str = "") -> list[str]:
    return [
        p.read_text(encoding="utf-8") for p in sorted(folder.glob("*.eml")) if template_subject in p.read_text("utf-8")
    ]


@pytest.fixture
def saas(monkeypatch, world, admin):
    monkeypatch.setenv("ERP_TENANCY", "saas")
    return world


def member_client(app):
    c = app.test_client()
    r = c.post("/api/auth/login", json={"username": MEMBER_EMAIL, "password": MEMBER_PASSWORD})
    return c, r


def run_trials(app) -> dict:
    return container_of(app).get("jobs").run("trial.lifecycle")


def free_bucket(w: World, used: int = 2) -> int:
    """A Free bucket of AI runs of the calendar month: 3 runs, `used` taken."""
    return int(
        _one(
            "INSERT INTO usage_buckets (company_id, meter, source, period_start, period_end, allowance, used) "
            "VALUES (:c, 'ai_runs', 'free', :s, :e, 3, :u) RETURNING id",
            c=w.company,
            s=datetime(2027, 1, 1, 5, tzinfo=UTC),
            e=datetime(2027, 2, 1, 5, tzinfo=UTC),
            u=used,
        )
    )


# ---------------------------------------------------------------- QA-28 and QA-45


@pytest.mark.unscoped_sql("the trial job reads the running trials of every company")
def test_qa28_trial_once_notices_once_back_to_free_with_seats_suspended(app, saas, admin, clock, mails):
    w = saas
    clock.set(START)
    member, r = member_client(app)
    assert r.status_code == 200, r.get_json()
    bucket = free_bucket(w)  # QA-45: one Free run left before the trial

    st = admin.get("/api/account/trial").get_json()
    assert (st["plan"], st["kind"], st["status"], st["trialAvailable"], st["trial"]) == (
        "FREE",
        "tier",
        "active",
        True,
        None,
    )

    r = admin.post("/api/account/trial", json={})
    assert r.status_code == 201, r.get_json()
    assert r.get_json() == {
        "plan": "BUSINESS",
        "status": "trialing",
        "startedAt": "2027-01-04T15:00:00Z",
        "endsAt": "2027-02-03T15:00:00Z",
        "aiRuns": {"allowance": 30, "used": 0},
    }
    # start twice -> one trial
    again = admin.post("/api/account/trial", json={})
    assert again.status_code == 409 and again.get_json() == {"error": "trial_used"}
    assert _one("SELECT count(*) FROM trial_history WHERE company_id = :c", c=w.company) == 1
    trial = _rows(
        "SELECT status, source, plan_code, amount, features->'limit.seats', features->'limit.warehouses', "
        "features ? 'agent.A6', features ? 'agent.A7', features->'trial.ai_runs_total' "
        "FROM account_subscriptions WHERE company_id = :c AND kind = 'trial'",
        c=w.company,
    )
    assert trial == [("trialing", "trial", "BUSINESS", 0, 10, 2, True, False, 30)]
    assert _rows(
        "SELECT source, allowance, used, period_end FROM usage_buckets WHERE company_id = :c AND meter = 'ai_runs' "
        "ORDER BY source",
        c=w.company,
    ) == [("free", 3, 2, datetime(2027, 2, 1, 5, tzinfo=UTC)), ("trial", 30, 0, datetime(2027, 2, 3, 15, tzinfo=UTC))]
    st = admin.get("/api/account/trial").get_json()
    assert (st["kind"], st["trialAvailable"], st["trial"]["daysLeft"], st["trial"]["notice"]) == (
        "trial",
        False,
        30,
        None,
    )
    assert st["seats"]["limit"] == 10 and st["seats"]["used"] >= 2

    # days 7, 23 and 28: each notice once (the job runs every hour: twice here)
    for day, notice in ((7, "d7"), (23, "d23"), (28, "d28")):
        clock.set(START + timedelta(days=day, hours=1))
        assert run_trials(app) == {notice: 1}
        assert run_trials(app) == {}
        assert admin.get("/api/account/trial").get_json()["trial"]["notice"] == notice
    notes = _rows(
        "SELECT details->>'notice' FROM subscription_events WHERE company_id = :c AND event = 'trial_notice' ORDER BY id",
        c=w.company,
    )
    assert notes == [("d7",), ("d23",), ("d28",)]
    owner_mails = [m for m in sent(mails) if OWNER_EMAIL in m]
    assert len(owner_mails) == 3
    assert "une semaine" in owner_mails[0] or "one week" in owner_mails[0]
    assert sum("prend fin dans" in m or "ends in" in m for m in owner_mails) == 2

    # day 30: back to Free, the extra seat suspended, the owner keeps the account area
    clock.set(START + timedelta(days=30, minutes=1))
    assert run_trials(app) == {"expired": 1}
    assert run_trials(app) == {}
    assert _rows(
        "SELECT kind, status, source FROM account_subscriptions WHERE company_id = :c AND kind IN ('tier', 'trial') "
        "AND status IN ('trialing', 'active', 'past_due', 'unpaid')",
        c=w.company,
    ) == [("tier", "active", "free")]
    assert _one("SELECT status FROM account_subscriptions WHERE company_id = :c AND kind = 'trial'", c=w.company) == (
        "expired"
    )
    assert _rows("SELECT outcome FROM trial_history WHERE company_id = :c", c=w.company) == [("expired",)]
    events = [
        e for (e,) in _rows("SELECT event FROM subscription_events WHERE company_id = :c ORDER BY id", c=w.company)
    ]
    assert events[-2:] == ["trial_expired", "free_started"] and "trial_started" in events
    seats = dict(_rows("SELECT user_id, seat_state FROM user_companies WHERE company_id = :c", c=w.company))
    assert seats[w.member] == "suspended" and seats.get(w.owner, "active") == "active"
    # the suspended member: signed out, cannot sign in again; the data stays
    assert member.get("/api/auth/me").status_code == 401
    again, r = member_client(app)
    assert r.status_code == 403 and r.get_json() == {"error": "seat_suspended"}
    assert _one("SELECT active FROM users WHERE id = :u", u=w.member) is True
    # the owner: My plan and the trial status (read / export mode after the trial)
    assert admin.get("/api/account/plan").status_code == 200
    st = admin.get("/api/account/trial").get_json()
    assert (st["plan"], st["kind"], st["trialAvailable"]) == ("FREE", "tier", False)
    assert st["trial"]["status"] == "expired" and st["readOnlyReason"] == "trial_expired"
    assert st["seats"]["limit"] == 1 and st["seats"]["choiceNeeded"] is True
    # QA-45: the Free run left before the trial is left after it
    assert _rows("SELECT allowance, used, reserved FROM usage_buckets WHERE id = :b", b=bucket) == [(3, 2, 0)]

    # the owner chooses who keeps the seat
    r = admin.put("/api/account/seats", json={"keepUserIds": [w.owner, w.member]})
    assert r.status_code == 422 and r.get_json()["field"] == "keepUserIds"
    assert r.get_json()["detail"] == {"limit": 1, "used": 2}
    r = admin.put("/api/account/seats", json={"keepUserIds": [w.member]})
    assert r.status_code == 422 and r.get_json() == {
        "error": "invalid_value",
        "field": "keepUserIds",
        "detail": {"owner": w.owner},
    }
    assert admin.put("/api/account/seats", json={"keepUserIds": [999999]}).get_json()["error"] == "unknown_ref"
    assert admin.put("/api/account/seats", json={}).get_json() == {"error": "required", "field": "keepUserIds"}
    r = admin.put("/api/account/seats", json={"keepUserIds": [w.owner]})
    assert r.status_code == 200 and r.get_json()["choiceNeeded"] is False
    reasons = dict(_rows("SELECT user_id, suspended_reason FROM user_companies WHERE company_id = :c", c=w.company))
    assert reasons[w.member] == "seat_limit"


@pytest.mark.unscoped_sql("the trial job reads the running trials of every company")
def test_qa28_after_the_trial_writes_stop_and_open_orders_stay_readable(app, saas, admin, clock):
    """The read / export mode of the non-Free features: decided by the capability service (task T4, decision 0040
    §7) from the rows the trial leaves (expired trial row with its features, Free live, trial_history expired)."""
    pytest.importorskip("powererp.core.capabilities")
    clock.set(START)
    assert admin.post("/api/account/trial", json={}).status_code == 201
    assert new_po(admin, "990001").status_code == 201  # purchasing: in Business, so in the trial
    clock.set(START + timedelta(days=30, minutes=1))
    assert run_trials(app) == {"expired": 1}
    r = new_po(admin, "990002")
    assert r.status_code == 403 and r.get_json()["error"] == "module_read_only"
    assert r.get_json()["detail"]["reason"] == "trial_expired"
    orders = admin.get("/api/purchase-orders?size=500")  # one page: the demo data holds many orders
    assert orders.status_code == 200 and any(o.get("cPO") == "990001" for o in orders.get_json()["items"])


def test_the_trial_refusals(app, saas, admin, clock):
    w = saas
    clock.set(START)
    # not the owner (not an administrator): 403
    member, r = member_client(app)
    assert member.post("/api/account/trial", json={}).get_json() == {"error": "forbidden"}
    assert member.get("/api/account/seats").status_code == 403
    banner = member.get("/api/account/trial")  # the banner: every user, the seats counted, the members not listed
    assert banner.status_code == 200 and "members" not in banner.get_json()["seats"]
    assert "members" in admin.get("/api/account/trial").get_json()["seats"]
    # an open checkout: not from Free
    _exec(
        "INSERT INTO checkout_sessions (company_id, kind, status, expires_at) VALUES (:c, 'subscription', 'open', :e)",
        c=w.company,
        e=START + timedelta(minutes=30),
    )
    assert admin.post("/api/account/trial", json={}).get_json() == {"error": "not_free"}
    assert admin.get("/api/account/trial").get_json()["trialAvailable"] is False
    _exec("UPDATE checkout_sessions SET status = 'expired' WHERE company_id = :c", c=w.company)
    # a body that is not a JSON object
    r = admin.post("/api/account/trial", data="x", content_type="application/json")
    assert r.status_code == 400
    assert admin.post("/api/account/trial", json={}).status_code == 201


def test_a_paid_tier_cannot_start_a_trial(app, saas, admin, clock):
    w = saas
    clock.set(START)
    plan = _business_plan()
    price = _one(
        "INSERT INTO plan_prices (plan_id, interval_unit, interval_count, amount) VALUES (:p, 'month', 1, 249) "
        "RETURNING id",
        p=plan,
    )
    _exec(
        "UPDATE account_subscriptions SET status = 'cancelled', ended_at = now() WHERE company_id = :c "
        "AND kind IN ('tier', 'trial') AND status IN ('trialing', 'active', 'past_due', 'unpaid')",
        c=w.company,
    )
    _exec(
        "INSERT INTO account_subscriptions (account_id, company_id, plan_id, plan_price_id, plan_code, plan_name_en, "
        "plan_name_fr, interval_unit, interval_count, amount, status, source, kind) VALUES (:a, :c, :p, :pr, "
        "'BUSINESS', 'Business', 'Opérations', 'month', 1, 249, 'active', 'stripe', 'tier')",
        a=w.account,
        c=w.company,
        p=plan,
        pr=price,
    )
    assert admin.post("/api/account/trial", json={}).get_json() == {"error": "not_free"}
    st = admin.get("/api/account/trial").get_json()
    assert (st["plan"], st["trialAvailable"]) == ("BUSINESS", False)


def test_single_tenant_sees_no_trial_nor_seat(app, admin, world, clock):
    """ERP_TENANCY=single (the default): no plan, no trial, no seat, the job does nothing."""
    clock.set(START)
    assert admin.get("/api/account/trial").get_json() == {}
    assert admin.post("/api/account/trial", json={}).status_code == 404
    assert admin.get("/api/account/seats").status_code == 404
    assert admin.put("/api/account/seats", json={"keepUserIds": [world.owner]}).status_code == 404
    assert run_trials(app) == {}
    assert _one("SELECT count(*) FROM trial_history") == 0


@pytest.mark.unscoped_sql("the trial job reads the running trials of every company")
def test_a_suspended_seat_keeps_its_suspension_when_the_user_is_edited(app, saas, admin, clock):
    w = saas
    clock.set(START)
    assert admin.post("/api/account/trial", json={}).status_code == 201
    clock.set(START + timedelta(days=31))
    assert run_trials(app) == {"expired": 1}
    r = admin.put(f"/api/users/{w.member}", json={"name": "Luc G.", "companies": [{"companyId": w.company}]})
    assert r.status_code == 200, r.get_json()
    assert _rows(
        "SELECT seat_state, suspended_reason FROM user_companies WHERE user_id = :u AND company_id = :c",
        u=w.member,
        c=w.company,
    ) == [("suspended", "trial_expired")]


# ---------------------------------------------------------------- the seats of new and re-activated users (0040 §4)


def _role_code(w: World) -> str:
    return str(_one("SELECT code FROM roles WHERE account_id = :a AND NOT is_admin ORDER BY id LIMIT 1", a=w.account))


def _seats_full(w: World) -> dict:
    return {"error": "limit_reached", "field": "seats", "detail": {"limit": 1, "used": 2}}


def test_a_new_user_needs_a_free_seat(app, saas, admin, mails, monkeypatch):
    """Free has one seat, held by the owner (and the member luc of the fixture): an invitation is refused before
    anything is written or mailed; with seats to spare it goes through."""
    w = saas
    monkeypatch.setenv("ERP_PUBLIC_URL", "https://erp.example.test")
    body = {
        "username": "eve",
        "name": "Eve",
        "role": _role_code(w),
        "email": "eve@example.com",
        "allCompanies": False,
        "companies": [{"companyId": w.company, "branchIds": []}],
    }
    r = admin.post("/api/users", json=body)
    assert (r.status_code, r.get_json()) == (409, _seats_full(w))
    assert _one("SELECT count(*) FROM users WHERE username = 'eve'") == 0 and sent(mails) == []
    give_seats(w.company, 3)
    r = admin.post("/api/users", json=body)
    assert r.status_code == 201, r.get_json()


def test_a_reactivated_user_needs_a_free_seat(app, saas, admin):
    w = saas
    assert admin.put(f"/api/users/{w.member}", json={"active": False}).status_code == 200
    r = admin.put(f"/api/users/{w.member}", json={"active": True})
    assert (r.status_code, r.get_json()) == (
        409,
        {"error": "limit_reached", "field": "seats", "detail": {"limit": 1, "used": 1}},
    )
    assert _one("SELECT active FROM users WHERE id = :u", u=w.member) is False
    # an edit of an active user that adds no seat is not checked (luc keeps its seat, the company is full)
    give_seats(w.company, 2)
    assert admin.put(f"/api/users/{w.member}", json={"active": True}).status_code == 200
    give_seats(w.company, 1)
    assert admin.put(f"/api/users/{w.member}", json={"name": "Luc G."}).status_code == 200


def test_an_invitation_is_accepted_only_within_the_seats(app, saas, admin, mails, monkeypatch):
    """The seat is counted from the invitation; the plan may have shrunk before the invitee accepts (a trial that
    ended): 409 limit_reached/seats, the invitation stays open."""
    w = saas
    monkeypatch.setenv("ERP_PUBLIC_URL", "https://erp.example.test")
    give_seats(w.company, 3)
    r = admin.post(
        "/api/users",
        json={
            "username": "eve",
            "name": "Eve",
            "role": _role_code(w),
            "email": "eve@example.com",
            "allCompanies": False,
            "companies": [{"companyId": w.company, "branchIds": []}],
        },
    )
    assert r.status_code == 201, r.get_json()
    msg = message_from_string(sent(mails)[-1], policy=email_policy)
    token = re.search(r"#invite=([A-Za-z0-9_-]+)", msg.get_body(("plain",)).get_content()).group(1)
    give_seats(w.company, 2)
    anon = app.test_client()
    accept = {"token": token, "password": "Eve-password-2027"}
    r = anon.post("/api/auth/invite/accept", json=accept)
    assert (r.status_code, r.get_json()) == (
        409,
        {"error": "limit_reached", "field": "seats", "detail": {"limit": 2, "used": 3}},
    )
    assert _one("SELECT email_verified_at IS NULL FROM users WHERE username = 'eve'") is True
    give_seats(w.company, 3)
    assert anon.post("/api/auth/invite/accept", json=accept).status_code == 204


def test_only_the_owner_starts_the_trial_and_chooses_the_seats(app, saas, admin, clock):
    """Another administrator of the account: 403 forbidden/owner (no billing.manage permission yet)."""
    w = saas
    clock.set(START)
    other = int(
        _one(
            "INSERT INTO users (account_id, username, name, email, role_id, lang, active, password_hash, "
            "all_companies, email_verified_at) SELECT :a, 'second', 'Second admin', 'second@example.com', r.id, "
            "'fr', true, :h, true, now() FROM roles r WHERE r.account_id = :a AND r.is_admin ORDER BY r.id LIMIT 1 "
            "RETURNING id",
            a=w.account,
            h=generate_password_hash(MEMBER_PASSWORD),
        )
    )
    give_seats(w.company)
    c = app.test_client()
    r = c.post("/api/auth/login", json={"username": "second@example.com", "password": MEMBER_PASSWORD})
    assert r.status_code == 200, r.get_json()
    forbidden = {"error": "forbidden", "field": "owner"}
    r = c.post("/api/account/trial", json={})
    assert (r.status_code, r.get_json()) == (403, forbidden)
    r = c.put("/api/account/seats", json={"keepUserIds": [w.owner, other]})
    assert (r.status_code, r.get_json()) == (403, forbidden)
    assert c.get("/api/account/seats").status_code == 200  # reading stays open to the administrators
    assert _one("SELECT count(*) FROM trial_history WHERE company_id = :c", c=w.company) == 0
    assert admin.post("/api/account/trial", json={}).status_code == 201  # the owner


# ---------------------------------------------------------------- the purge clock (0040 §8)


@pytest.mark.unscoped_sql("the purge clock reads every account")
def test_the_inactivity_purge_clock_and_its_notices(app, saas, admin, clock, mails):
    w = saas
    clock.set(START)
    with database.unit_of_work():
        assert platform_settings.inactive_purge_days() == 365
        assert platform_settings.inactive_purge_notice_days() == [30, 7]
    jobs = container_of(app).get("jobs")
    last = START - timedelta(days=340)  # the purge is due on day 365: 25 days from now, inside the 30-day notice
    _exec("UPDATE users SET last_login = :l WHERE account_id = :a", l=last, a=w.account)
    purge_day = (last.astimezone(_zone()) + timedelta(days=365)).date()

    # the purge day is this job's; the notices are mailed by "account.purge", the job that purges (one sender)
    jobs.run("account.inactivity")
    assert _one("SELECT purge_after FROM accounts WHERE id = :a", a=w.account) == purge_day
    assert len(sent(mails, OWNER_EMAIL)) == 0
    jobs.run("account.purge")
    assert len(sent(mails, OWNER_EMAIL)) == 1
    jobs.run("account.inactivity")
    jobs.run("account.purge")
    assert len(sent(mails, OWNER_EMAIL)) == 1  # once
    clock.set(START + timedelta(days=20))  # 5 days left: the 7-day notice
    for _ in range(2):
        jobs.run("account.inactivity")
        jobs.run("account.purge")
    assert len(sent(mails, OWNER_EMAIL)) == 2
    # any login stops the clock
    _exec("UPDATE users SET last_login = :l WHERE id = :u", l=START + timedelta(days=20), u=w.owner)
    jobs.run("account.inactivity")
    assert _one("SELECT purge_after FROM accounts WHERE id = :a", a=w.account) is None


def test_the_purge_clock_settings(app, admin):
    make_operator()  # the administrator, made a platform operator
    body = admin.get("/api/platform/settings").get_json()
    assert (body["inactivePurgeDays"], body["inactivePurgeNoticeDays"]) == (365, [30, 7])
    r = admin.put("/api/platform/settings", json={"inactivePurgeDays": 400, "inactivePurgeNoticeDays": [7, 60]})
    assert r.status_code == 200
    assert (r.get_json()["inactivePurgeDays"], r.get_json()["inactivePurgeNoticeDays"]) == (400, [60, 7])
    for field, value in (
        ("inactivePurgeDays", 10),
        ("inactivePurgeNoticeDays", "30"),
        ("inactivePurgeNoticeDays", [0]),
    ):
        r = admin.put("/api/platform/settings", json={field: value})
        assert r.status_code == 422 and r.get_json() == {"error": "invalid_value", "field": field}, field


def _zone():
    from powererp.core.values import business_tz

    with database.unit_of_work():
        return business_tz()
