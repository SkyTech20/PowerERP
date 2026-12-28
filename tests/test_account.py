"""The account data (docs/decisions/0038 §5, 0040 §8): the export of a company (queued, built by the job, downloaded,
expired), the closing of the account and the purge (closing, and inactivity with its notices at 30 and 7 days)."""

import io
import json
import zipfile
from datetime import date, timedelta

import pytest
from sqlalchemy import func, select, update
from test_signup import PW, FakeSMTP, go_online, sign_up, text_of

from powererp import database, settings
from powererp.container import container_of
from powererp.core import clock as business_clock
from powererp.core import mail, platform_settings
from powererp.models import (
    Account,
    AccountExport,
    AccountSubscription,
    AuditEvent,
    Company,
    PlanPrice,
    PolicyAcceptance,
    User,
)


@pytest.fixture
def online(app, admin, monkeypatch):
    return go_online(app, admin, monkeypatch)


@pytest.fixture
def owner(online, monkeypatch, tmp_path):
    """A new account through the sign-up (the online service of test_signup): (its signed-in owner, the
    verification's answer). The exports go to a temporary folder."""
    monkeypatch.setenv("ERP_EXPORT_DIR", str(tmp_path / "exports"))
    c, out, _token = sign_up(online)
    return c, out


def job(app, name):
    """The work of a job, called directly as the job runner does (as the owner of the tables)."""
    fn = container_of(app).get("jobs").jobs[name].run
    with database.as_owner():
        return fn()


# ---------------------------------------------------------------- export
def test_an_export_is_queued_built_downloaded_and_expires(app, owner, clock):
    c, out = owner
    r = c.post("/api/account/exports", json={})
    assert r.status_code == 202 and r.get_json()["status"] == "queued"
    export_id = r.get_json()["id"]
    r = c.post("/api/account/exports", json={})
    assert r.status_code == 429 and r.get_json() == {"error": "too_many_attempts"}  # one at a time
    assert c.get(f"/api/account/exports/{export_id}/file").status_code == 404  # not ready yet
    assert job(app, "account.exports") == 1
    (listed,) = c.get("/api/account/exports").get_json()
    assert listed["id"] == export_id and listed["status"] == "ready" and listed["companyId"] == out["company"]["id"]
    r = c.get(f"/api/account/exports/{export_id}/file")
    assert r.status_code == 200 and r.mimetype == "application/zip"
    with zipfile.ZipFile(io.BytesIO(r.data)) as z:
        names = set(z.namelist())
        data = json.loads(z.read("data.json"))
        account = json.loads(z.read("account.json"))
    assert {"data.json", "account.json", "tax_codes.xlsx", "uoms.xlsx"} <= names
    assert {row["company_id"] for row in data["tax_codes"]} == {out["company"]["id"]}  # its own company only
    assert account["company"]["id"] == out["company"]["id"] and account["users"][0]["email"] == out["user"]["email"]
    assert "password_hash" not in json.dumps(account) and "password_hash" not in json.dumps(data)
    with database.session_scope() as s:
        events = s.scalars(select(AuditEvent.event).where(AuditEvent.account_id == out["account"]["id"])).all()
        assert "account_exported" in events
    clock.advance(days=8)
    assert c.get("/api/account/exports").get_json()[0]["status"] == "expired"
    r = c.get(f"/api/account/exports/{export_id}/file")
    assert r.status_code == 410 and r.get_json() == {"error": "expired"}
    job(app, "account.exports")  # the file goes
    with database.session_scope() as s:
        assert s.get(AccountExport, export_id).file_path == ""


def test_an_export_names_a_company_of_the_account(owner, admin):
    c, _out = owner
    with database.session_scope() as s:
        other = s.scalar(select(Company.id).where(Company.account_id == 1).order_by(Company.id))
    r = c.post("/api/account/exports", json={"companyId": other})
    assert r.status_code == 422 and r.get_json() == {"error": "unknown_ref", "field": "companyId"}
    r = c.post("/api/account/exports", json={"companyId": "x"})
    assert r.status_code == 422 and r.get_json() == {"error": "invalid_value", "field": "companyId"}


def test_another_account_cannot_download_an_export(app, owner, admin, monkeypatch):
    c, _out = owner
    export_id = c.post("/api/account/exports", json={}).get_json()["id"]
    job(app, "account.exports")
    for policy in ("terms", "privacy"):  # the administrator of account 1 accepts the policies published
        assert admin.post("/api/legal/accept", json={"policy": policy, "version": 1}).status_code == 204
    assert admin.get(f"/api/account/exports/{export_id}/file").status_code == 404
    assert all(e["id"] != export_id for e in admin.get("/api/account/exports").get_json())


# ---------------------------------------------------------------- close and purge
def test_closing_the_account_then_the_purge(app, owner, clock):
    c, out = owner
    account_id = out["account"]["id"]
    export_id = c.post("/api/account/exports", json={}).get_json()["id"]
    job(app, "account.exports")
    r = c.post("/api/account/close", json={"confirm": "wrong"})
    assert r.status_code == 422 and r.get_json() == {"error": "invalid_value", "field": "confirm"}
    FakeSMTP.sent = []
    r = c.post("/api/account/close", json={"confirm": " érablière NORD inc. ", "password": PW})
    assert r.status_code == 202 and r.get_json()["status"] == "closing"
    # 30 days later, the password asked again (decision 0051; it was the same day)
    assert date.fromisoformat(r.get_json()["purgeOn"]) == business_clock.today() + timedelta(days=30)
    (msg,) = FakeSMTP.sent
    assert msg["To"] == out["user"]["email"] and "Érablière Nord inc." in text_of(msg)
    r = c.post("/api/account/close", json={"confirm": "Érablière Nord inc.", "password": PW})
    assert r.status_code == 409 and r.get_json() == {"error": "invalid_status", "detail": "closing"}
    with database.session_scope() as s:
        path = s.get(AccountExport, export_id).file_path
    assert account_id not in job(app, "account.purge")["purged"]
    clock.advance(days=31)
    done = job(app, "account.purge")
    assert account_id in done["purged"]
    with database.session_scope() as s:
        a = s.get(Account, account_id)
        assert a.status == "closed" and a.closed_at is not None
        users = s.scalars(select(User).where(User.account_id == account_id)).all()
        assert users and all(u.deleted_at is not None and not u.active and u.name == "" for u in users)
        assert all(u.email == out["user"]["email"] or u.email for u in users)
        assert (
            s.scalar(select(func.count()).select_from(AccountExport).where(AccountExport.account_id == account_id)) == 0
        )
        # kept: the companies (names), the billing records, the policy acceptances
        assert s.scalar(select(func.count()).select_from(Company).where(Company.account_id == account_id)) == 1
        subs = select(func.count()).select_from(AccountSubscription).where(AccountSubscription.account_id == account_id)
        assert s.scalar(subs) == 1
        accepted = select(func.count()).select_from(PolicyAcceptance).where(PolicyAcceptance.account_id == account_id)
        assert s.scalar(accepted) == 2
        # no personal data left on the account and its companies (decision 0038 §5)
        assert s.get(Account, account_id).billing_email == ""
        assert set(s.scalars(select(Company.billing_email).where(Company.account_id == account_id))) == {""}
    from powererp.modules.account import AccountRepository

    with database.unit_of_work():
        assert AccountRepository.rows_of_companies(account_id) == 0
    import pathlib

    assert not pathlib.Path(path).exists()
    assert c.get("/api/auth/me").status_code == 401  # signed out for good


def test_the_inactivity_purge_mails_at_30_and_7_days_then_purges(app, owner, clock):
    _c, out = owner
    account_id = out["account"]["id"]
    with database.session_scope() as s:  # nobody of the other accounts is watched by this test
        last = clock.now()
        s.execute(update(User).where(User.account_id == account_id).values(last_login=last))
    FakeSMTP.sent = []
    clock.advance(days=300)
    assert account_id not in job(app, "account.purge")["noticed"]
    clock.advance(days=36)  # 29 days left
    assert account_id in job(app, "account.purge")["noticed"]
    assert account_id not in job(app, "account.purge")["noticed"]  # once per notice
    (msg,) = [m for m in FakeSMTP.sent if m["To"] == out["user"]["email"]]
    assert "30" in text_of(msg)
    clock.advance(days=23)  # 6 days left
    assert account_id in job(app, "account.purge")["noticed"]
    with database.session_scope() as s:
        notices = s.scalars(
            select(AuditEvent.details).where(AuditEvent.account_id == account_id, AuditEvent.event == "purge_notice")
        ).all()
        assert sorted(d["days"] for d in notices) == [7, 30]
    clock.advance(days=7)
    assert account_id in job(app, "account.purge")["purged"]
    with database.session_scope() as s:
        assert s.get(Account, account_id).status == "closed"


def test_the_inactivity_purge_never_comes_without_the_last_notice(app, owner, clock):
    """The setting lowered (365 -> 180) past an account's deadline: the 7-day notice goes first and the purge waits
    7 days. A notice that could not be mailed is not recorded and the purge waits for it."""
    _c, out = owner
    account_id = out["account"]["id"]
    with database.session_scope() as s:
        s.execute(update(User).where(User.account_id == account_id).values(last_login=clock.now()))
    clock.advance(days=200)
    settings.set_setting(platform_settings.PREFIX + "inactive_purge_days", "180")
    sender = settings.get_setting(mail.PLATFORM_KEY)
    settings.set_setting(mail.PLATFORM_KEY, "")  # no mail can go: no notice recorded, nothing purged
    done = job(app, "account.purge")
    settings.set_setting(mail.PLATFORM_KEY, sender)
    assert account_id not in done["purged"] and account_id not in done["noticed"]
    FakeSMTP.sent = []
    done = job(app, "account.purge")
    assert account_id in done["noticed"] and account_id not in done["purged"]
    (msg,) = [m for m in FakeSMTP.sent if m["To"] == out["user"]["email"]]
    assert (clock.now().date() + timedelta(days=7)).isoformat() in text_of(msg)
    clock.advance(days=6)
    done = job(app, "account.purge")
    assert account_id not in done["purged"] and account_id not in done["noticed"]  # notice sent once, still waiting
    with database.session_scope() as s:
        assert s.get(Account, account_id).status == "active"
    clock.advance(days=1)
    assert account_id in job(app, "account.purge")["purged"]


def test_a_login_stops_the_inactivity_clock_and_paid_accounts_are_kept(app, owner, clock):
    _c, out = owner
    account_id = out["account"]["id"]
    with database.session_scope() as s:
        s.execute(update(User).where(User.account_id == account_id).values(last_login=clock.now()))
    clock.advance(days=400)
    with database.session_scope() as s:  # a paid live tier
        sub = s.scalar(select(AccountSubscription).where(AccountSubscription.account_id == account_id))
        price = PlanPrice(plan_id=sub.plan_id, interval_unit="month", interval_count=1, amount=29, currency="CAD")
        s.add(price)
        s.flush()
        s.execute(
            update(AccountSubscription)
            .where(AccountSubscription.account_id == account_id)
            .values(source="manual", plan_code="TEAM", plan_price_id=price.id)
        )
    done = job(app, "account.purge")
    assert account_id not in done["purged"] and account_id not in done["noticed"]
    with database.session_scope() as s:
        assert s.get(Account, account_id).status == "active"


def test_the_platform_account_and_single_mode_are_never_purged(app, admin, clock, monkeypatch):
    clock.advance(days=4000)
    assert job(app, "account.purge") == {"purged": [], "noticed": []}  # single mode: nothing
    monkeypatch.setenv("ERP_TENANCY", "saas")
    with database.session_scope() as s:
        s.execute(update(User).where(User.username == "admin").values(platform_role="operator"))
    assert 1 not in job(app, "account.purge")["purged"]
    with database.session_scope() as s:
        assert s.get(Account, 1).status == "active"


def test_an_agent_key_cannot_close_the_account(app, owner):
    from conftest import API_KEY

    r = app.test_client().post("/api/account/close", json={"confirm": "x"}, headers={"X-API-Key": API_KEY})
    assert r.status_code in (401, 403)
