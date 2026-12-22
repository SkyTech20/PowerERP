"""Plans, prices, subscriptions, My plan and the platform settings (docs/decisions/0038 sections 3, 5 and 7)."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from powererp import database
from powererp.models import Account, AccountSubscription, PlanPrice, SubscriptionEvent, User

PLANS = "/api/platform/plans"


def make_operator(username="admin"):
    with database.session_scope() as s:
        s.execute(update(User).where(User.username == username).values(platform_role="operator"))


@pytest.fixture
def operator(admin):
    """The administrator, made a platform operator."""
    make_operator()
    return admin


def account_id():
    with database.session_scope() as s:
        return s.scalar(select(Account.id).order_by(Account.id).limit(1))


def plan_body(code="CRM", modules=("master", "crm"), **over):
    body = {
        "code": code,
        "nameEn": code.title(),
        "nameFr": code.title() + " FR",
        "public": True,
        "active": True,
        "sort": 10,
        "modules": list(modules),
        "limits": {"max_users": 5},
        "prices": [
            {"labelEn": "Monthly", "labelFr": "Mensuel", "interval": {"unit": "month", "count": 1}, "amount": "49"},
            {"labelEn": "Yearly", "labelFr": "Annuel", "interval": {"unit": "year", "count": 1}, "amount": "490.00"},
        ],
    }
    body.update(over)
    return body


def new_plan(client, **kw):
    r = client.post(PLANS, json=plan_body(**kw))
    assert r.status_code == 201, r.get_json()
    return r.get_json()


def subscribe(client, plan, price_index=0, **over):
    body = {"planCode": plan["code"], "priceId": plan["prices"][price_index]["id"], **over}
    return client.post(f"/api/platform/accounts/{account_id()}/subscriptions", json=body)


# ------------------------------------------------------------------ who may call
def test_the_platform_routes_are_for_the_operator_only(admin, client, login):
    assert admin.get(PLANS).status_code == 403  # an account administrator is not the operator
    assert client.get(PLANS).status_code == 403  # the API key
    assert login(["sales.invoices:view"]).get(PLANS).status_code == 403
    make_operator()
    assert admin.get(PLANS).status_code == 200
    assert admin.get("/api/platform/modules").get_json()[0] == {
        "key": "master",
        "nameEn": "Master data",
        "nameFr": "Données de base",
        "requires": [],
    }
    assert {"key": "max_branches", "default": 1} in admin.get("/api/platform/limits").get_json()


def test_an_agent_key_never_reaches_the_platform_routes(operator, app):
    from test_agent_keys import agent, make_key

    key = make_key(operator, "plan-robot")["key"]
    assert agent(app, key).get(PLANS).status_code == 403


# ------------------------------------------------------------------ plans and prices
def test_create_read_and_list_a_plan(operator):
    plan = new_plan(operator)
    assert plan["code"] == "CRM" and plan["modules"] == ["master", "crm"] and plan["limits"] == {"max_users": 5}
    assert [p["amount"] for p in plan["prices"]] == ["49.00", "490.00"]
    assert plan["prices"][0]["interval"] == {"unit": "month", "count": 1} and plan["prices"][0]["currency"] == "CAD"
    assert operator.get(f"{PLANS}/{plan['id']}").get_json() == plan
    assert [p["code"] for p in operator.get(PLANS).get_json()] == ["CRM"]
    assert operator.post(PLANS, json=plan_body(code="crm")).get_json() == {"error": "duplicate", "field": "code"}


@pytest.mark.parametrize(
    "over, error, field",
    [
        ({"code": ""}, "required", "code"),
        ({"code": "A B"}, "invalid_value", "code"),
        ({"modules": [], "limits": {}}, "required", "modules"),
        ({"modules": ["master", "rocket"]}, "unknown_module", "modules"),
        ({"limits": {"max_rockets": 1}}, "unknown_limit", "limits"),
        ({"limits": {"max_users": -2}}, "invalid_value", "limits"),
        ({"prices": [{"interval": {"unit": "hour", "count": 1}, "amount": "1"}]}, "invalid_choice", "interval.unit"),
        ({"prices": [{"interval": {"unit": "day", "count": 400}, "amount": "1"}]}, "invalid_value", "interval.count"),
        ({"prices": [{"interval": {"unit": "day", "count": 1}, "amount": "-1"}]}, "negative", "amount"),
        (
            {"prices": [{"interval": {"unit": "day", "count": 1}, "amount": "1", "currency": "USD"}]},
            "invalid_choice",
            "currency",
        ),
        ({"prices": []}, "required", "prices"),  # active and public: offered, so it needs a price
    ],
)
def test_plan_validation(operator, over, error, field):
    r = operator.post(PLANS, json=plan_body(**over))
    assert r.status_code == 422 and (r.get_json()["error"], r.get_json()["field"]) == (error, field)


def test_an_add_on_plan_gives_limits_without_modules(operator):
    plan = new_plan(operator, code="PLUS5", modules=(), limits={"max_branches": 5})
    assert plan["modules"] == [] and plan["limits"] == {"max_branches": 5}
    # a private or inactive plan may have no price
    assert operator.post(PLANS, json=plan_body(code="HIDDEN", public=False, prices=[])).status_code == 201


def test_a_changed_price_is_a_new_row_and_a_price_left_out_is_deactivated(operator):
    plan = new_plan(operator)
    monthly, yearly = plan["prices"]
    assert subscribe(operator, plan).status_code == 201
    sent = [
        {**monthly, "amount": "59.00", "labelEn": "Monthly 2027"},  # a new amount: a new price
        {**yearly, "labelEn": "Yearly, 2 months free"},  # only the label: the same price
    ]
    after = operator.put(f"{PLANS}/{plan['id']}", json={"prices": sent}).get_json()
    by_id = {p["id"]: p for p in after["prices"]}
    assert by_id[monthly["id"]]["active"] is False and by_id[monthly["id"]]["amount"] == "49.00"
    assert by_id[yearly["id"]]["labelEn"] == "Yearly, 2 months free" and by_id[yearly["id"]]["active"] is True
    new = [p for p in after["prices"] if p["id"] not in (monthly["id"], yearly["id"])]
    assert len(new) == 1 and new[0]["amount"] == "59.00" and new[0]["active"] is True
    # the yearly one left out: deactivated, never deleted
    after = operator.put(f"{PLANS}/{plan['id']}", json={"prices": [new[0]]}).get_json()
    assert {p["id"]: p["active"] for p in after["prices"]}[yearly["id"]] is False
    with database.session_scope() as s:
        assert s.scalar(select(PlanPrice.amount).where(PlanPrice.id == monthly["id"])) == 49
    # the subscription keeps what was bought
    sub = operator.get(f"/api/platform/accounts/{account_id()}").get_json()["subscriptions"][0]
    assert sub["amount"] == "49.00" and sub["priceId"] == monthly["id"]


def test_a_plan_edit_never_changes_a_subscription(operator):
    plan = new_plan(operator)
    sub = subscribe(operator, plan).get_json()
    operator.put(f"{PLANS}/{plan['id']}", json={"modules": ["master", "crm", "rep"], "limits": {"max_users": 1}})
    again = operator.get(f"/api/platform/accounts/{account_id()}").get_json()["subscriptions"][0]
    assert again["id"] == sub["id"] and again["modules"] == ["master", "crm"] and again["limits"] == {"max_users": 5}


def test_delete_a_plan_only_while_nobody_subscribed(operator):
    unused = new_plan(operator, code="UNUSED")
    assert operator.delete(f"{PLANS}/{unused['id']}").status_code == 204
    assert operator.get(f"{PLANS}/{unused['id']}").status_code == 404
    used = new_plan(operator)
    subscribe(operator, used)
    r = operator.delete(f"{PLANS}/{used['id']}")
    assert r.status_code == 409 and r.get_json()["error"] == "in_use"


# ------------------------------------------------------------------ subscriptions
def test_activate_a_plan(operator):
    plan = new_plan(operator)
    r = subscribe(operator, plan, 1, notes="cheque 1234")
    assert r.status_code == 201
    sub = r.get_json()
    assert sub["status"] == "active" and sub["source"] == "manual" and sub["planCode"] == "CRM"
    assert (
        sub["interval"] == {"unit": "year", "count": 1} and sub["amount"] == "490.00" and sub["notes"] == "cheque 1234"
    )
    start = datetime.fromisoformat(sub["currentPeriodStart"].replace("Z", "+00:00"))
    end = datetime.fromisoformat(sub["currentPeriodEnd"].replace("Z", "+00:00"))
    assert 365 <= (end - start).days <= 366  # one year after the start
    r = subscribe(operator, plan)
    assert r.status_code == 409 and r.get_json() == {"error": "already_subscribed", "field": "planCode"}
    detail = operator.get(f"/api/platform/accounts/{account_id()}").get_json()
    assert [e["event"] for e in detail["events"]] == ["activated"]


def test_activation_refusals(operator):
    plan = new_plan(operator)
    assert operator.post("/api/platform/accounts/999999/subscriptions", json={"planCode": "CRM"}).status_code == 404
    r = subscribe(operator, plan, priceId=999999)
    assert r.status_code == 422 and r.get_json() == {"error": "unknown_ref", "field": "priceId"}
    r = subscribe(operator, plan, periodEnd="2020-01-01")
    assert r.status_code == 422 and r.get_json()["field"] == "periodEnd"
    ap = new_plan(operator, code="AP", modules=("master", "ap"))
    r = subscribe(operator, ap)
    assert r.status_code == 409 and r.get_json()["detail"] == {"module": "ap", "requires": "pur"}
    off = new_plan(operator, code="OFF", active=False)
    r = subscribe(operator, off)
    assert r.status_code == 409 and r.get_json() == {"error": "inactive", "field": "planCode"}


def test_subscription_actions(operator):
    sub = subscribe(operator, new_plan(operator)).get_json()
    url = f"/api/platform/subscriptions/{sub['id']}"
    r = operator.post(f"{url}/suspend", json={"reason": "unpaid"})
    assert r.status_code == 200 and r.get_json()["status"] == "suspended" and r.get_json()["readOnlyUntil"]
    r = operator.post(f"{url}/suspend", json={})
    assert r.status_code == 409 and r.get_json() == {"error": "invalid_status", "detail": "suspended"}
    assert operator.post(f"{url}/resume", json={}).get_json()["status"] == "active"
    assert operator.post(f"{url}/renew", json={}).get_json() == {"error": "required", "field": "periodEnd"}
    end = (datetime.now(UTC) + timedelta(days=800)).date().isoformat()
    renewed = operator.post(f"{url}/renew", json={"periodEnd": end}).get_json()
    assert renewed["status"] == "active" and renewed["currentPeriodEnd"].startswith(end[:4])
    r = operator.post(f"{url}/cancel", json={"atPeriodEnd": True}).get_json()
    assert r["status"] == "active" and r["cancelAtPeriodEnd"] is True
    r = operator.post(f"{url}/cancel", json={}).get_json()
    assert r["status"] == "cancelled" and r["endedAt"]
    assert operator.post(f"{url}/fly", json={}).status_code == 404
    events = operator.get(f"/api/platform/accounts/{account_id()}").get_json()["events"]
    assert [e["event"] for e in reversed(events)] == [
        "activated",
        "suspended",
        "resumed",
        "renewed",
        "cancelled",
        "cancelled",
    ]


def test_suspend_and_resume_an_account(operator):
    aid = account_id()
    r = operator.post(f"/api/platform/accounts/{aid}/suspend")
    assert r.status_code == 200 and r.get_json()["status"] == "suspended"
    assert operator.post(f"/api/platform/accounts/{aid}/suspend").get_json()["error"] == "invalid_status"
    assert operator.post(f"/api/platform/accounts/{aid}/resume").get_json()["status"] == "active"


def test_accounts_list_and_detail(operator):
    subscribe(operator, new_plan(operator))
    page = operator.get("/api/platform/accounts?size=10").get_json()
    assert page["total"] >= 1 and page["size"] == 10
    item = page["items"][0]
    assert {"id", "name", "status", "createdAt", "modules", "readOnly", "branches", "users", "subscriptions"} <= set(
        item
    )
    assert item["subscriptions"] == 1 and item["branches"]["used"] >= 1
    assert operator.get("/api/platform/accounts?q=no-such-account").get_json()["total"] == 0
    detail = operator.get(f"/api/platform/accounts/{account_id()}").get_json()
    assert detail["companies"] and set(detail["companies"][0]) == {"id", "code", "name"}
    assert operator.get("/api/platform/accounts/999999").status_code == 404


def test_the_expiry_job_ends_the_subscriptions_past_their_period(operator, app):
    from powererp.container import container_of
    from powererp.modules.billing import run_expiry

    sub = subscribe(operator, new_plan(operator)).get_json()
    past = datetime.now(UTC) - timedelta(days=2)
    with database.session_scope() as s:
        s.execute(
            update(AccountSubscription)
            .where(AccountSubscription.id == sub["id"])
            .values(current_period_start=past - timedelta(days=30), current_period_end=past)
        )
    assert run_expiry(container_of(app)) == 1
    with database.session_scope() as s:
        row = s.execute(select(AccountSubscription).where(AccountSubscription.id == sub["id"])).scalar_one()
        assert row.status == "expired" and abs((row.ended_at - past).total_seconds()) < 1
        events = [e.event for e in s.scalars(select(SubscriptionEvent).order_by(SubscriptionEvent.id))]
    assert events[-1] == "expired"
    assert run_expiry(container_of(app)) == 0


# ------------------------------------------------------------------ My plan
def test_my_plan_lists_subscriptions_and_offered_plans(operator, login):
    plan = new_plan(operator)
    new_plan(operator, code="SECRET", public=False, prices=[])
    subscribe(operator, plan)
    me = login(["sales.invoices:view"])  # every user reads it
    body = me.get("/api/account/plan?lang=en").get_json()
    assert [s["planCode"] for s in body["subscriptions"]] == ["CRM"] and body["subscriptions"][0]["planName"] == "Crm"
    assert [a["code"] for a in body["available"]] == ["CRM"]
    assert body["available"][0]["prices"][0] == {
        "id": plan["prices"][0]["id"],
        "label": "Monthly",
        "interval": {"unit": "month", "count": 1},
        "amount": "49.00",
        "currency": "CAD",
    }
    assert set(body["limits"]) == {"max_branches", "max_companies", "max_users", "max_agent_keys", "max_storage_mb"}
    fr = me.get("/api/account/plan?lang=fr").get_json()
    assert fr["available"][0]["prices"][0]["label"] == "Mensuel"
    # asking is for the account administrator
    assert me.post("/api/account/plan/request", json={"planCode": "CRM", "priceId": 1}).status_code == 403


def test_request_a_plan(operator):
    plan = new_plan(operator, code="PROD", modules=("master", "inv", "prod"))
    r = operator.post("/api/account/plan/request", json={"planCode": "PROD", "priceId": plan["prices"][1]["id"]})
    assert r.status_code == 202 and r.get_json() == {"status": "requested"}
    detail = operator.get(f"/api/platform/accounts/{account_id()}").get_json()
    assert detail["requests"][0]["planCode"] == "PROD" and detail["requests"][0]["amount"] == "490.00"
    r = operator.post("/api/account/plan/request", json={"planCode": "PROD", "priceId": 999999})
    assert r.status_code == 422 and r.get_json() == {"error": "unknown_ref", "field": "priceId"}
    assert operator.post("/api/account/plan/request", json={"planCode": "NOPE", "priceId": 1}).status_code == 404
    subscribe(operator, plan)
    r = operator.post("/api/account/plan/request", json={"planCode": "PROD", "priceId": plan["prices"][0]["id"]})
    assert r.status_code == 409 and r.get_json()["error"] == "already_subscribed"
    assert operator.get(f"/api/platform/accounts/{account_id()}").get_json()["requests"] == []


# ------------------------------------------------------------------ platform settings
def test_platform_settings_defaults_and_save(operator):
    body = operator.get("/api/platform/settings").get_json()
    assert {k: body[k] for k in ("readonlyDays", "purgeDays", "billingGraceDays", "policyNoticeDays")} == {
        "readonlyDays": 365,
        "purgeDays": 365,
        "billingGraceDays": 7,
        "policyNoticeDays": 30,
    }
    assert body["mailDailyCap"] == 2000 and body["turnstileSiteKey"] == "" and body["turnstileSecretSet"] is False
    assert body["mail"]["provider"] == "" and body["mail"]["hasSecret"] is False
    r = operator.put("/api/platform/settings", json={"readonlyDays": 90, "mailDailyCap": 0, "turnstileSiteKey": "0x4A"})
    assert r.status_code == 200
    assert (r.get_json()["readonlyDays"], r.get_json()["mailDailyCap"], r.get_json()["turnstileSiteKey"]) == (
        90,
        0,
        "0x4A",
    )
    assert operator.get("/api/platform/settings").get_json()["purgeDays"] == 365  # not sent: kept
    for field, value in (("purgeDays", 0), ("billingGraceDays", 4000), ("mailDailyCap", -1), ("readonlyDays", "x")):
        r = operator.put("/api/platform/settings", json={field: value})
        assert r.status_code == 422 and r.get_json() == {"error": "invalid_value", "field": field}, field


def test_platform_mail_sender(operator, monkeypatch):
    smtp = {
        "provider": "smtp",
        "host": "smtp.example.com",
        "port": 587,
        "security": "starttls",
        "username": "erp",
        "fromAddress": "no-reply@example.com",
    }
    r = operator.put("/api/platform/settings", json={"mail": smtp})
    assert r.status_code == 200 and r.get_json()["mail"]["host"] == "smtp.example.com"
    assert r.get_json()["mail"]["hasPassword"] is False and "password" not in r.get_json()["mail"]
    for over, error, field in (
        ({"provider": "pigeon"}, "invalid_choice", "mail.provider"),
        ({"host": ""}, "required", "mail.host"),
        ({"port": 70000}, "invalid_value", "mail.port"),
        ({"security": "none"}, "invalid_choice", "mail.security"),
        ({"fromAddress": "nobody"}, "invalid_value", "mail.fromAddress"),
    ):
        r = operator.put("/api/platform/settings", json={"mail": {**smtp, **over}})
        assert r.status_code == 422 and r.get_json() == {"error": error, "field": field}, over
    ses = {"provider": "ses", "region": "ca-central-1", "accessKeyId": "AKIAEXAMPLE", "fromAddress": "a@example.com"}
    r = operator.put("/api/platform/settings", json={"mail": ses})
    assert r.get_json() == {"error": "required", "field": "mail.secretAccessKey"}
    monkeypatch.delenv("ERP_SECRETS_KEY", raising=False)
    r = operator.put("/api/platform/settings", json={"mail": {**ses, "secretAccessKey": "s3cr3t"}})
    assert r.status_code == 503 and r.get_json() == {"error": "secrets_unavailable", "field": "mail.secretAccessKey"}
    # no sender configured is answered before anything is sent
    operator.put("/api/platform/settings", json={"mail": {"provider": ""}})
    r = operator.post("/api/platform/settings/mail-test", json={"to": "x@example.com"})
    assert r.status_code == 503 and r.get_json()["error"] == "mail_not_configured"


def test_platform_mail_secret_is_encrypted_and_never_answered(operator, monkeypatch):
    fernet = pytest.importorskip("cryptography.fernet")
    monkeypatch.setenv("ERP_SECRETS_KEY", fernet.Fernet.generate_key().decode())
    ses = {"provider": "ses", "region": "ca-central-1", "accessKeyId": "AKIAEXAMPLE", "fromAddress": "a@example.com"}
    r = operator.put("/api/platform/settings", json={"mail": {**ses, "secretAccessKey": "s3cr3t-value"}})
    assert r.status_code == 200 and r.get_json()["mail"]["hasSecret"] is True
    assert "s3cr3t-value" not in r.get_data(as_text=True)
    from powererp import settings
    from powererp.core import mail, platform_settings

    with database.unit_of_work():
        stored = platform_settings.mail_stored()
        assert "s3cr3t-value" not in str(stored)
        # the sender of core/mail.py reads what Platform > Settings wrote
        sender = mail.PlatformMail.from_json(settings.get_setting(mail.PLATFORM_KEY))
        assert sender.configured and mail.decrypt_secret(sender.secret_access_key_enc) == "s3cr3t-value"
    # not sent: kept; "": cleared
    assert operator.put("/api/platform/settings", json={"mail": ses}).get_json()["mail"]["hasSecret"] is True
    r = operator.put("/api/platform/settings", json={"mail": {**ses, "secretAccessKey": ""}})
    assert r.get_json() == {"error": "required", "field": "mail.secretAccessKey"}
