"""The stored owner of an account and the seats of a company added (docs/decisions/0040 §4 and §16, wave 6 notes).

- The sign-up verification stores the owner (accounts.owner_user_id); My plan says who it is (`owner`, `isOwner`).
- Another administrator cannot switch the owner off, demote or delete it (409 owner_protected), nor hand the account
  over (403 forbidden/owner); the owner hands it to another active administrator (audited `owner_transferred`), who
  then is the only one to start the trial.
- A company added to the account starts on Free and the users of every company take a seat there at once: over the
  limit, 409 limit_reached/seats and nothing is created.
- GET /api/auth/me `demoData`: the "Demo ERP" banner only for a company that holds the demo dataset.
- ERP_TENANCY=single: nothing of it (no owner route, nobody protected as the owner, the banner as before).
"""

from __future__ import annotations

from conftest import give_seats
from sqlalchemy import text
from test_signup import online, sign_up  # noqa: F401 (the fixture `online`)
from werkzeug.security import generate_password_hash

from powererp import database

SECOND_EMAIL = "luc@erabliere.example"
SECOND_PW = "Second-admin-pw-2027"


def _one(sql: str, **params):
    with database.engine.begin() as con:
        return con.execute(text(sql), params).scalar()


def _exec(sql: str, **params) -> None:
    with database.engine.begin() as con:
        con.execute(text(sql), params)


def add_user(account: int, username: str, email: str, admin: bool = True, all_companies: bool = True) -> int:
    """A user of the account who signs in (verified e-mail), with its ADMIN (or another) role, and who accepted the
    policies in effect (as the account's first user did: the legal gate lets it work)."""
    role = _one(
        "SELECT id FROM roles WHERE account_id = :a AND is_admin = :adm AND active ORDER BY id LIMIT 1",
        a=account,
        adm=admin,
    )
    user = int(
        _one(
            "INSERT INTO users (account_id, username, name, email, role_id, lang, active, password_hash, all_companies, "
            "email_verified_at) VALUES (:a, :n, 'Luc Gagnon', :e, :r, 'fr', true, :h, :all, now()) RETURNING id",
            a=account,
            n=username,
            e=email,
            r=role,
            h=generate_password_hash(SECOND_PW),
            all=all_companies,
        )
    )
    _exec(
        "INSERT INTO policy_acceptances (user_id, account_id, policy, version, locale, source) SELECT :u, account_id, "
        "policy, version, locale, source FROM policy_acceptances WHERE account_id = :a AND user_id = (SELECT min(user_id) "
        "FROM policy_acceptances WHERE account_id = :a)",
        u=user,
        a=account,
    )
    return user


def login(app, email: str, password: str):
    c = app.test_client()
    r = c.post("/api/auth/login", json={"username": email, "password": password})
    assert r.status_code == 200, r.get_json()
    return c


def test_the_signup_stores_the_owner_and_my_plan_names_it(online):  # noqa: F811
    c, out, _token = sign_up(online)
    account, user = out["account"]["id"], out["user"]["id"]
    assert _one("SELECT owner_user_id FROM accounts WHERE id = :a", a=account) == user
    assert c.get("/api/account/owner").get_json() == {
        "owner": {"userId": user, "name": "Marie Tremblay"},
        "isOwner": True,
    }
    trial = c.get("/api/account/trial").get_json()
    assert trial["isOwner"] is True and trial["owner"] == {"userId": user, "name": "Marie Tremblay"}
    # a new company of a customer holds no demo data: no "Demo ERP" banner
    assert c.get("/api/auth/me").get_json()["demoData"] is False


def test_another_admin_cannot_touch_the_owner_and_the_owner_hands_the_account_over(online):  # noqa: F811
    owner_c, out, _token = sign_up(online)
    account, owner, company = out["account"]["id"], out["user"]["id"], out["company"]["id"]
    give_seats(company)  # Free has one seat: this test is about the owner, not the seats
    second = add_user(account, "luc", SECOND_EMAIL)
    member = add_user(account, "zoe", "zoe@erabliere.example", admin=False)
    other_account = int(_one("SELECT min(id) FROM accounts"))
    stranger = int(_one("SELECT id FROM users WHERE account_id = :a ORDER BY id LIMIT 1", a=other_account))
    luc = login(online, SECOND_EMAIL, SECOND_PW)

    # another administrator: the owner cannot be switched off, demoted or deleted; no transfer, no trial
    r = luc.put(f"/api/users/{owner}", json={"active": False})
    assert (r.status_code, r.get_json()) == (409, {"error": "owner_protected", "field": "active"})
    r = luc.put(f"/api/users/{owner}", json={"role": "USER"})
    assert (r.status_code, r.get_json()) == (409, {"error": "owner_protected", "field": "role"})
    r = luc.delete(f"/api/users/{owner}")
    assert (r.status_code, r.get_json()) == (409, {"error": "owner_protected"})
    r = luc.post("/api/account/owner", json={"userId": second})
    assert (r.status_code, r.get_json()) == (403, {"error": "forbidden", "field": "owner"})
    assert luc.get("/api/account/owner").get_json()["isOwner"] is False
    assert luc.get("/api/account/trial").get_json()["isOwner"] is False
    # the owner may still change its own name (only the role and the active flag are protected)
    assert owner_c.put(f"/api/users/{owner}", json={"name": "Marie T."}).status_code == 200

    # the owner's transfer: checked, then done and audited
    for payload, error in (
        ({}, {"error": "required", "field": "userId"}),
        ({"userId": "8"}, {"error": "invalid_value", "field": "userId"}),
        ({"userId": True}, {"error": "invalid_value", "field": "userId"}),
        ({"userId": owner}, {"error": "invalid_value", "field": "userId", "detail": "already_owner"}),
        ({"userId": 99_999_999}, {"error": "unknown_ref", "field": "userId"}),
        ({"userId": stranger}, {"error": "unknown_ref", "field": "userId"}),
        ({"userId": member}, {"error": "invalid_value", "field": "userId", "detail": "not_admin"}),
    ):
        r = owner_c.post("/api/account/owner", json=payload)
        assert (r.status_code, r.get_json()) == (422, error), payload
    assert _one("SELECT owner_user_id FROM accounts WHERE id = :a", a=account) == owner
    r = owner_c.post("/api/account/owner", json={"userId": second})
    assert r.status_code == 200, r.get_json()
    assert r.get_json() == {"owner": {"userId": second, "name": "Luc Gagnon"}, "isOwner": False}
    assert _one("SELECT owner_user_id FROM accounts WHERE id = :a", a=account) == second
    details = _one(
        "SELECT details FROM audit_log WHERE event = 'owner_transferred' AND account_id = :a ORDER BY id DESC LIMIT 1",
        a=account,
    )
    assert details == {"from": owner, "to": second}

    # the roles are swapped: the new owner is protected, the former one is an administrator like the others
    r = owner_c.put(f"/api/users/{second}", json={"active": False})
    assert (r.status_code, r.get_json()["error"]) == (409, "owner_protected")
    r = owner_c.post("/api/account/trial", json={})
    assert (r.status_code, r.get_json()) == (403, {"error": "forbidden", "field": "owner"})
    assert luc.put(f"/api/users/{owner}", json={"role": "USER"}).status_code == 200
    assert luc.get("/api/account/owner").get_json()["isOwner"] is True


def test_only_the_owner_changes_the_owners_email_or_password(online):  # noqa: F811
    """Another administrator (or an Agent Key) cannot take the owner's login over: no new e-mail, no new password for
    the owner (409 owner_protected/email, /password); the owner still changes its own password."""
    owner_c, out, _token = sign_up(online)
    account, owner, company = out["account"]["id"], out["user"]["id"], out["company"]["id"]
    give_seats(company)
    second = add_user(account, "luc", SECOND_EMAIL)
    luc = login(online, SECOND_EMAIL, SECOND_PW)
    before = _one("SELECT password_hash FROM users WHERE id = :u", u=owner)

    r = luc.put(f"/api/users/{owner}", json={"email": "thief@example.com"})
    assert (r.status_code, r.get_json()) == (409, {"error": "owner_protected", "field": "email"})
    r = luc.put(f"/api/users/{owner}", json={"password": "Taken-over-pw-2027"})
    assert (r.status_code, r.get_json()) == (409, {"error": "owner_protected", "field": "password"})
    assert _one("SELECT password_hash FROM users WHERE id = :u", u=owner) == before
    assert _one("SELECT email FROM users WHERE id = :u", u=owner) == out["user"]["email"]
    # the same e-mail sent back (any case) is no change
    r = luc.put(f"/api/users/{owner}", json={"email": out["user"]["email"].upper(), "name": "Marie T."})
    assert r.status_code == 200, r.get_json()

    # the owner sets its own new password; another administrator's password stays the administrators' business
    r = owner_c.put(f"/api/users/{owner}", json={"password": "Owner-new-pw-2027"})
    assert r.status_code == 200, r.get_json()
    assert owner_c.get("/api/auth/me").status_code == 200  # its own session goes on
    assert owner_c.put(f"/api/users/{second}", json={"password": "Second-new-pw-2027"}).status_code == 200


def test_a_transfer_goes_to_an_active_administrator_who_signs_in(online):  # noqa: F811
    owner_c, out, _token = sign_up(online)
    account = out["account"]["id"]
    give_seats(out["company"]["id"])
    off = add_user(account, "off", "off@erabliere.example")
    invited = add_user(account, "inv", "inv@erabliere.example")
    _exec("UPDATE users SET active = false WHERE id = :u", u=off)
    _exec("UPDATE users SET password_hash = '!pending' WHERE id = :u", u=invited)  # an invitation not accepted yet
    for user in (off, invited):
        r = owner_c.post("/api/account/owner", json={"userId": user})
        assert (r.status_code, r.get_json()) == (
            422,
            {"error": "invalid_value", "field": "userId", "detail": "not_admin"},
        )


def test_the_owner_falls_back_to_the_oldest_administrator_when_none_is_stored(online):  # noqa: F811
    owner_c, out, _token = sign_up(online)
    account, owner = out["account"]["id"], out["user"]["id"]
    _exec("UPDATE accounts SET owner_user_id = NULL WHERE id = :a", a=account)
    assert owner_c.get("/api/account/owner").get_json()["owner"]["userId"] == owner
    _exec("UPDATE accounts SET owner_user_id = 99999999 WHERE id = :a", a=account)  # a user that is gone
    assert owner_c.get("/api/account/owner").get_json()["isOwner"] is True


def test_a_company_added_checks_the_seats_of_the_users_of_every_company(online):  # noqa: F811
    owner_c, out, _token = sign_up(online)
    account = out["account"]["id"]
    give_seats(out["company"]["id"])
    # and more companies (what an operator's plan sets), over the seats just given (set_tier_value starts again from
    # the plan version's features)
    _exec(
        "UPDATE account_subscriptions SET features = features || '{\"limit.companies\": -1}'::jsonb "
        "WHERE company_id = :c AND kind = 'tier' AND status = 'active'",
        c=out["company"]["id"],
    )
    second = add_user(account, "luc", SECOND_EMAIL)  # an administrator: every company
    before = int(_one("SELECT count(*) FROM companies WHERE account_id = :a", a=account))
    new = {"code": "NORD2", "name": "Nord deux inc.", "province": "QC", "currency": "CAD"}
    r = owner_c.post("/api/companies", json=new)
    assert r.status_code == 409, r.get_json()
    assert r.get_json() == {"error": "limit_reached", "field": "seats", "detail": {"limit": 1, "used": 2}}
    assert int(_one("SELECT count(*) FROM companies WHERE account_id = :a", a=account)) == before  # rolled back

    # the second administrator switched off: the company is added, on Free
    _exec("UPDATE users SET active = false WHERE id = :u", u=second)
    r = owner_c.post("/api/companies", json=new)
    assert r.status_code == 201, r.get_json()
    cid = r.get_json()["id"]
    assert (
        _one(
            "SELECT plan_code FROM account_subscriptions WHERE company_id = :c AND kind = 'tier' AND status = 'active'",
            c=cid,
        )
        == "FREE"
    )
    assert _one("SELECT count(*) FROM subscription_events WHERE company_id = :c AND event = 'free_started'", c=cid) == 1

    # reactivating a company counts its seats again: switched off, the second administrator back, then on again
    assert owner_c.put(f"/api/companies/{cid}", json={"active": False}).status_code == 200
    _exec("UPDATE users SET active = true WHERE id = :u", u=second)
    r = owner_c.put(f"/api/companies/{cid}", json={"active": True})
    assert (r.status_code, r.get_json()["field"]) == (409, "seats")


def test_a_company_is_added_without_a_tier_when_no_free_plan_is_in_the_catalog(online, monkeypatch):  # noqa: F811
    """Adding a company never depends on the trial's catalog: with no Free plan (the registry seed not run) the company
    is created without a tier row (the account's limits apply to it), not refused with 409 trial_unavailable."""
    from powererp.container import container_of

    owner_c, out, _token = sign_up(online)
    give_seats(out["company"]["id"])  # fills the tier's features snapshot, then more companies on top
    _exec(
        "UPDATE account_subscriptions SET features = features || '{\"limit.companies\": -1}'::jsonb "
        "WHERE company_id = :c AND kind = 'tier' AND status = 'active'",
        c=out["company"]["id"],
    )
    monkeypatch.setattr(container_of(online).get("trials").repo, "free_plan", lambda: None)
    new = {"code": "NORD3", "name": "Nord trois inc.", "province": "QC", "currency": "CAD"}
    r = owner_c.post("/api/companies", json=new)
    assert r.status_code == 201, r.get_json()
    cid = r.get_json()["id"]
    assert _one("SELECT count(*) FROM account_subscriptions WHERE company_id = :c", c=cid) == 0


def test_a_single_client_server_has_no_owner(app, admin):
    """ERP_TENANCY=single: no owner route, the oldest administrator is not protected, the demo banner as before."""
    assert admin.get("/api/account/owner").status_code == 404
    assert admin.post("/api/account/owner", json={"userId": 1}).status_code == 404
    account = int(_one("SELECT min(id) FROM accounts"))
    oldest = int(_one("SELECT id FROM users WHERE username = 'admin'"))
    add_user(account, "admin2", "admin2@example.com")
    _exec("UPDATE users SET name = 'Second' WHERE username = 'admin2'")
    other = app.test_client()
    assert other.post("/api/auth/login", json={"username": "admin2", "password": SECOND_PW}).status_code == 200
    r = other.put(f"/api/users/{oldest}", json={"role": "USER"})
    assert r.status_code == 200, r.get_json()
    assert other.get("/api/auth/me").get_json()["demoData"] is True


def test_the_demo_banner_follows_the_demo_first_session(online):  # noqa: F811
    c, _out, _token = sign_up(online)
    for step, payload in (
        ("company", {"name": "Démo inc.", "province": "QC", "timezone": "America/Toronto"}),
        ("needs", {"needs": ["inventory"], "industry": "retail", "staffRange": "2-5"}),
        ("plan", {"choice": "free"}),
    ):
        assert c.put(f"/api/account/onboarding/{step}", json=payload).status_code == 200
    assert c.get("/api/auth/me").get_json()["demoData"] is False
    assert c.put("/api/account/onboarding/first_session", json={"choice": "demo"}).status_code == 200
    assert c.get("/api/auth/me").get_json()["demoData"] is True


def test_the_platform_operator_company_shows_no_demo_banner(app, admin, monkeypatch):
    """The SaaS platform's own company (the operator's): no "Demo ERP" banner, its first session was not the demo."""
    monkeypatch.setenv("ERP_TENANCY", "saas")
    assert admin.get("/api/auth/me").get_json()["demoData"] is False
