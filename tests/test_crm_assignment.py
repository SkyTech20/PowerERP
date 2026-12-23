"""CRM assignment, scoring and web-to-lead (decisions 0039 §2.4, §2.7, §2.8 and 0041 §2 / W2; task C of wave W2).

- Assignment: round robin per team (fair when leads arrive at the same time), territory and source rules, the default
  team, the members' capacity, "Assign now", the manual override (logged, inside the record scope), the assignee's
  activity.
- Scoring: the rules (source, value, recency, fields), 0..100 on the lead's payload ("score"), recomputed on change
  and on demand.
- Web-to-lead: the public form creates one lead per idempotency key, a wrong / disabled token is 404, the rate limit
  429, the honeypot, the plan (crm.advanced; the contacts limit refuses with a neutral answer and tells the owner
  once), the tenant isolation and single tenancy.
"""

from __future__ import annotations

import threading
from collections import Counter

import pytest
from sqlalchemy import select

from powererp import config, database
from powererp.models import OutboxEvent

API = "/api/v1/crm"
PUBLIC = "/api/v1/public/crm/web-leads"
EDIT = ["crm.pipeline:view", "crm.pipeline:create", "crm.pipeline:edit"]


def _ok(r, status=200):
    assert r.status_code == status, r.get_json()
    return r.get_json()


def _username(c):
    return c.get("/api/auth/me").get_json()["username"]


@pytest.fixture
def team(admin, login):
    """Team DIRECT (round robin on) with three members u1, u2, u3; team EST with u4; stage NEW; source WEB."""
    users = [_username(login(EDIT)) for _ in range(4)]
    members = [{"cUser": u, "iCapacity": 0, "lPaused": False, "lActive": True} for u in users[:3]]
    _ok(
        admin.post(
            f"{API}/teams",
            json={"cCode": "DIRECT", "cDescFR": "Directes", "lAssignEnabled": True, "members": members},
        ),
        201,
    )
    est = [{"cUser": users[3], "iCapacity": 0, "lPaused": False, "lActive": True}]
    _ok(
        admin.post(f"{API}/teams", json={"cCode": "EST", "cDescFR": "Est", "lAssignEnabled": True, "members": est}), 201
    )
    _ok(admin.post(f"{API}/stages", json={"cCode": "NEW", "iSeq": 10, "dDefaultProbability": "10"}), 201)
    _ok(admin.post("/api/v1/utm/sources", json={"cCode": "WEB", "cDescFR": "Site"}), 201)
    return users


def _rules(admin, **body):
    return _ok(admin.put(f"{API}/settings/assignment", json={"lEnabled": True, "cDefaultTeam": "DIRECT", **body}))


def _lead(c, **body):
    return _ok(c.post(f"{API}/leads", json={"cName": "Lead", **body}), 201)


# ------------------------------------------------------------------ assignment
def test_round_robin_in_turn_and_fair_when_leads_arrive_at_the_same_time(app, admin, team):
    _rules(admin)
    first = [_lead(admin)["cSalesperson"] for _ in range(3)]
    assert first == team[:3]  # alphabetical, one after the other
    assert _lead(admin)["cSalesperson"] == team[0]  # and around again

    # 9 leads created at the same time by 9 clients: 3 each (the cursor row is locked while a lead is assigned)
    clients = []
    for _ in range(9):
        c = app.test_client()
        _ok(c.post("/api/auth/login", json={"username": "admin", "password": _admin_password()}))
        clients.append(c)
    got, errors = [], []
    start = threading.Barrier(len(clients))

    def create(c):
        try:
            start.wait()
            r = c.post(f"{API}/leads", json={"cName": "Rush"}, headers={"X-Requested-With": "PowerERP"})
            if r.status_code != 201:
                errors.append(r.get_json())
            else:
                got.append(r.get_json()["cSalesperson"])
        except Exception as e:  # pragma: no cover - shown by the assert below
            errors.append(repr(e))

    threads = [threading.Thread(target=create, args=(c,)) for c in clients]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert not errors, errors
    assert Counter(got) == {team[0]: 3, team[1]: 3, team[2]: 3}


def _admin_password():
    from conftest import ADMIN_PASSWORD

    return ADMIN_PASSWORD


def test_the_assignee_gets_an_activity_and_the_trail_says_why(admin, team):
    _rules(admin)
    lead = _lead(admin, cName="Usinage Tremblay")
    assert lead["cSalesperson"] == team[0] and lead["cTeam"] == "DIRECT" and lead["dAssigned"]
    acts = _ok(admin.get(f"{API}/leads/{lead['iNo']}/activities"))["items"]
    assert [(a["cAssignedUser"], a["cState"]) for a in acts] == [(team[0], "today")]
    assert "Usinage Tremblay" in acts[0]["cSummary"]
    items = _ok(admin.get(f"{API}/leads/{lead['iNo']}/timeline"))["items"]
    system = [i for i in items if i["type"] == "message" and i["cKind"] == "system"]
    assert system and team[0] in system[0]["cBody"] and "DIRECT" in system[0]["cBody"]
    # no notification asked: no activity
    _rules(admin, lNotify=False)
    quiet = _lead(admin)
    assert quiet["cSalesperson"] == team[1]
    assert _ok(admin.get(f"{API}/leads/{quiet['iNo']}/activities"))["items"] == []


def test_territory_and_source_rules_then_the_default_team(admin, team):
    _rules(
        admin,
        rules=[
            {"cKind": "territory", "cValue": "qc, nb", "cTeam": "EST"},
            {"cKind": "source", "cValue": "WEB", "cUser": team[2]},
        ],
    )
    quebec = _lead(admin, cProvince="QC", cSource="WEB")  # the first rule that matches wins
    assert (quebec["cTeam"], quebec["cSalesperson"]) == ("EST", team[3])
    web = _lead(admin, cProvince="ON", cSource="WEB")
    assert (web["cTeam"], web["cSalesperson"]) == ("", team[2])
    other = _lead(admin, cProvince="ON")
    assert (other["cTeam"], other["cSalesperson"]) == ("DIRECT", team[0])
    # a salesperson typed by the user is kept: the rules only take unassigned leads
    typed = _lead(admin, cProvince="QC", cSalesperson=team[1])
    assert typed["cSalesperson"] == team[1] and typed["cTeam"] == ""
    # the settings are checked
    for rule, field in (
        ({"cKind": "zip", "cValue": "H", "cTeam": "EST"}, "cKind"),
        ({"cKind": "territory", "cValue": " ", "cTeam": "EST"}, "cValue"),
        ({"cKind": "territory", "cValue": "QC"}, "cTeam"),
        ({"cKind": "territory", "cValue": "QC", "cTeam": "NOPE"}, "cTeam"),
        ({"cKind": "territory", "cValue": "QC", "cUser": "nobody-here"}, "cUser"),
    ):
        r = admin.put(f"{API}/settings/assignment", json={"lEnabled": True, "rules": [rule]})
        assert (r.status_code, r.get_json()["field"]) == (422, field), rule
    assert admin.put(f"{API}/settings/assignment", json={"cDefaultTeam": "NOPE"}).status_code == 422


def test_off_capacity_paused_and_assign_now(admin, team):
    # rules off: nothing assigned
    off = _lead(admin, cTeam="DIRECT")
    assert off["cSalesperson"] == ""
    r = admin.post(f"{API}/assign", json={})
    assert (r.status_code, r.get_json()["error"]) == (409, "invalid_status")
    # u1 paused, u2 capacity 1 (already used by the lead below): u3 takes the rest
    members = [
        {"cUser": team[0], "iCapacity": 0, "lPaused": True, "lActive": True},
        {"cUser": team[1], "iCapacity": 1, "lPaused": False, "lActive": True},
        {"cUser": team[2], "iCapacity": 0, "lPaused": False, "lActive": True},
    ]
    _ok(admin.put(f"{API}/teams/DIRECT", json={"cCode": "DIRECT", "lAssignEnabled": True, "members": members}))
    _rules(admin)
    assert _lead(admin)["cSalesperson"] == team[1]
    assert _lead(admin)["cSalesperson"] == team[2]
    assert _lead(admin)["cSalesperson"] == team[2]  # u2 is full
    # Assign now: the lead made while the rules were off
    assert _ok(admin.post(f"{API}/assign", json={"team": "DIRECT"})) == {"assigned": 1, "left": 0}
    assert _ok(admin.get(f"{API}/leads/{off['iNo']}"))["cSalesperson"] == team[2]


def test_manual_override_is_logged_notified_and_scoped(admin, login, team):
    _rules(admin)
    lead = _lead(admin)
    assert lead["cSalesperson"] == team[0]
    moved = _ok(admin.post(f"{API}/leads/{lead['iNo']}/assign", json={"cSalesperson": team[2], "cTeam": "EST"}))
    assert (moved["cSalesperson"], moved["cTeam"]) == (team[2], "EST")
    items = _ok(admin.get(f"{API}/leads/{lead['iNo']}/timeline"))["items"]
    assert any(i["type"] == "message" and i["cKind"] == "system" and "admin" in i["cBody"] for i in items)
    changes = [ch for i in items if i["type"] == "message" for ch in i["changes"] if ch["cField"] == "cSalesperson"]
    assert changes[0]["cOld"] == team[0] and changes[0]["cNew"] == team[2]
    acts = _ok(admin.get(f"{API}/leads/{lead['iNo']}/activities"))["items"]
    assert sorted(a["cAssignedUser"] for a in acts) == sorted([team[0], team[2]])
    # checks
    r = admin.post(f"{API}/leads/{lead['iNo']}/assign", json={})
    assert (r.status_code, r.get_json()["field"]) == (422, "cSalesperson")
    r = admin.post(f"{API}/leads/{lead['iNo']}/assign", json={"cSalesperson": "nobody-here"})
    assert (r.status_code, r.get_json()["field"]) == (422, "cSalesperson")
    assert admin.post(f"{API}/leads/999999/assign", json={"cSalesperson": team[1]}).status_code == 404
    # a rep (record scope "own") may not take another salesperson's lead: 404, its existence does not leak
    rep = login(EDIT)
    r = rep.post(f"{API}/leads/{lead['iNo']}/assign", json={"cSalesperson": _username(rep)})
    assert r.status_code == 404
    # without crm.pipeline:edit: 403
    viewer = login(["crm.pipeline:view"])
    assert viewer.post(f"{API}/leads/{lead['iNo']}/assign", json={"cSalesperson": team[1]}).status_code == 403


# ------------------------------------------------------------------ scoring
def test_scoring_rules_score_on_create_change_and_recompute(admin, team, clock):
    rules = [
        {"cKind": "field", "cField": "cEmail", "iPoints": 10},
        {"cKind": "field", "cField": "cPhone", "iPoints": 10},
        {"cKind": "source", "cValue": "WEB", "iPoints": 20},
        {"cKind": "value", "dMin": "10000", "iPoints": 50},
        {"cKind": "recency", "iDays": 7, "iPoints": 30},
    ]
    saved = _ok(admin.put(f"{API}/settings/scoring", json={"rules": rules}))
    assert [r["cKind"] for r in saved["rules"]] == ["field", "field", "source", "value", "recency"]
    assert saved["suggested"]
    lead = _lead(admin, cEmail="a@b.ca", cSource="WEB")
    assert lead["score"] == 10 + 20 + 30  # e-mail, source, created now
    changed = _ok(admin.put(f"{API}/leads/{lead['iNo']}", json={"cPhone": "514 555 0101", "dExpectedRevenue": "25000"}))
    assert changed["score"] == 100  # 120 kept at 100
    listed = _ok(admin.get(f"{API}/leads", query_string={"q": "Lead"}))["items"]
    assert any(x["iNo"] == lead["iNo"] and x["score"] == 100 for x in listed)
    # time passes: the recency points go when the leads are scored again
    clock.advance(days=10)
    assert _ok(admin.post(f"{API}/scoring/recompute"))["updated"] >= 1
    assert _ok(admin.get(f"{API}/leads/{lead['iNo']}"))["score"] == 90
    # no rule: the score stays as it is
    _ok(admin.put(f"{API}/settings/scoring", json={"rules": []}))
    assert _ok(admin.put(f"{API}/leads/{lead['iNo']}", json={"cPhone": ""}))["score"] == 90
    assert _ok(admin.post(f"{API}/scoring/recompute")) == {"updated": 0, "scored": 0}
    # a client cannot write it
    assert _ok(admin.put(f"{API}/leads/{lead['iNo']}", json={"score": 5}))["score"] == 90
    for rule, field in (
        ({"cKind": "mood", "iPoints": 1}, "cKind"),
        ({"cKind": "field", "cField": "cSecret", "iPoints": 1}, "cField"),
        ({"cKind": "value", "dMin": "abc", "iPoints": 1}, "dMin"),
        ({"cKind": "recency", "iDays": 0, "iPoints": 1}, "iDays"),
        ({"cKind": "source", "cValue": "WEB", "iPoints": 500}, "iPoints"),
    ):
        r = admin.put(f"{API}/settings/scoring", json={"rules": [rule]})
        assert (r.status_code, r.get_json()["field"]) == (422, field), rule


# ------------------------------------------------------------------ web-to-lead
def _enable(c, **body):
    return _ok(c.put(f"{API}/settings/web-form", json={"lEnabled": True, **body}))


def _post(anon, token, key="k-1", **fields):
    body = {"token": token, "idempotencyKey": key, "cContactName": "Julie", "cEmail": "julie@example.com", **fields}
    return anon.post(PUBLIC, data=body)


def _web_leads(c, q="julie@example.com"):
    return _ok(c.get(f"{API}/leads", query_string={"q": q}))["items"]


def test_web_form_creates_one_lead_per_key_assigned_and_never_tells_what_exists(admin, anon, team):
    form = _enable(admin, cTeam="DIRECT", cConsentFR="J'accepte", iRatePerHour=50)
    token = form["cToken"]
    assert token.startswith("wf_") and form["cEndpoint"].endswith(PUBLIC)
    assert (
        token in form["snippetFR"]
        and "J&#x27;accepte" in form["snippetFR"]
        and 'name="website_url"' in form["snippetFR"]
    )
    assert "Send" in form["snippetEN"] and form["refused"] == {"count": 0, "dLast": ""}
    _rules(admin)

    r = _post(anon, token, consent="1", cPartnerName="<b>Tremblay</b> inc.", cNotes="Besoin d'un ERP")
    assert r.status_code == 201 and r.get_json()["ok"] is True
    assert r.headers["Access-Control-Allow-Origin"] == "*"
    again = _post(anon, token, consent="1", cPartnerName="<b>Tremblay</b> inc.")  # a retry of the same submission
    assert (again.status_code, again.get_json()) == (201, r.get_json())
    leads = _web_leads(admin)
    assert len(leads) == 1
    lead = leads[0]
    # the source "web" (an existing WEB is used: codes ignore case)
    assert (lead["cSource"].lower(), lead["cTeam"], lead["cConsent"], lead["cPartnerName"], lead["cCreatedBy"]) == (
        "web",
        "DIRECT",
        "express",
        "Tremblay inc.",
        "web",
    )
    assert lead["cSalesperson"] == team[0]  # the assignment rules ran
    # the same person again, another submission: another lead, the same answer (an existing e-mail is not told)
    other = _post(anon, token, key="k-2")
    assert (other.status_code, other.get_json()) == (201, r.get_json())
    assert len(_web_leads(admin)) == 2
    # English answer; no key: the same fields the same day are one submission
    en = anon.post(PUBLIC, json={"token": token, "cEmail": "zed@example.com", "lang": "en"})
    assert en.status_code == 201 and en.get_json()["message"].startswith("Thank you")
    assert anon.post(PUBLIC, json={"token": token, "cEmail": "zed@example.com", "lang": "en"}).status_code == 201
    assert len(_web_leads(admin, "zed@example.com")) == 1
    # the preflight of a JSON caller
    pre = anon.open(PUBLIC, method="OPTIONS")
    assert pre.status_code == 204 and "Idempotency-Key" in pre.headers["Access-Control-Allow-Headers"]


def test_web_form_wrong_token_disabled_honeypot_and_checks(admin, anon, team):
    token = _enable(admin)["cToken"]
    for bad in ("", "nope", "wf_1_short", token[:-2] + "zz", "wf_999999_" + "x" * 32):
        r = _post(anon, bad)
        assert (r.status_code, r.get_json()["error"]) == (404, "not_found"), bad
    # the honeypot: answered as a success, nothing created
    r = _post(anon, token, key="bot", website_url="http://spam.example")
    assert r.status_code == 201 and r.get_json()["ok"] is True
    assert _web_leads(admin) == []
    r = anon.post(PUBLIC, data={"token": token, "cContactName": "No way to call back"})
    assert (r.status_code, r.get_json()["field"]) == (422, "cEmail")
    r = anon.post(PUBLIC, data={"token": token, "cEmail": "not-an-email"})
    assert (r.status_code, r.get_json()["field"]) == (422, "cEmail")
    # a new token: the old one stops working at once
    new = _ok(admin.post(f"{API}/settings/web-form/token"))["cToken"]
    assert new != token and _post(anon, token, key="old").status_code == 404
    assert _post(anon, new, key="new").status_code == 201
    # disabled: 404
    _ok(admin.put(f"{API}/settings/web-form", json={"lEnabled": False}))
    assert _post(anon, new, key="off").status_code == 404
    for body, field in (({"cTeam": "NOPE"}, "cTeam"), ({"iRatePerHour": 0}, "iRatePerHour")):
        r = admin.put(f"{API}/settings/web-form", json={"lEnabled": True, **body})
        assert (r.status_code, r.get_json()["field"]) == (422, field)


def test_web_form_rate_limit_429(admin, anon, team):
    token = _enable(admin, iRatePerHour=2)["cToken"]
    assert _post(anon, token, key="a").status_code == 201
    assert _post(anon, token, key="b", cEmail="b@example.com").status_code == 201
    r = _post(anon, token, key="c", cEmail="c@example.com")
    assert (r.status_code, r.get_json()["error"]) == (429, "too_many_attempts")
    assert len(_web_leads(admin, "example.com")) == 2


def test_web_form_honeypot_posts_cannot_shut_the_form(admin, anon, team):
    """The honeypot's spam counts with the refused posts (10 x the rate), not the company's rate: a robot filling the
    hidden field cannot make every real visitor get 429."""
    token = _enable(admin, iRatePerHour=2)["cToken"]
    for i in range(3):  # more than the rate
        assert _post(anon, token, key=f"bot{i}", website_url="http://spam.example").status_code == 201
    assert _post(anon, token, key="real").status_code == 201
    assert len(_web_leads(admin)) == 1


def test_web_form_captcha_through_turnstile(app, admin, anon, team, monkeypatch):
    token = _enable(admin)["cToken"]
    _turnstile(app, monkeypatch)
    assert 'data-sitekey="site-key-1"' in _ok(admin.get(f"{API}/settings/web-form"))["snippetFR"]
    r = _post(anon, token, key="no-captcha")
    assert (r.status_code, r.get_json()["error"]) == (422, "captcha_failed")
    r = _post(anon, token, key="bad", **{"cf-turnstile-response": "bad"})
    assert r.status_code == 422
    assert _post(anon, token, key="good", **{"cf-turnstile-response": "good"}).status_code == 201


def _submissions():
    """(idem_key, ip_hash, outcome) of the web form's submissions of the admin's company, oldest first."""
    from powererp.core import tenant
    from powererp.models.crm_automation import crm_web_submissions as t

    cid = _company_id()
    with tenant.use(cid), database.unit_of_work() as s:
        q = select(t.c.idem_key, t.c.ip_hash, t.c.outcome).where(t.c.company_id == cid).order_by(t.c.id)
        return [tuple(r) for r in s.execute(q).all()]


def _turnstile(app, monkeypatch, calls=None):
    from powererp.container import container_of

    captcha = container_of(app).get("captcha")
    monkeypatch.setattr(captcha, "site_key", lambda: "site-key-1")
    monkeypatch.setattr(captcha, "secret_of", lambda: "secret")

    def post(url, fields, timeout):
        if calls is not None:
            calls.append(fields["response"])
        return {"success": fields["response"] == "good"}

    monkeypatch.setattr(captcha, "post", post)


def test_web_form_refused_posts_count_toward_the_limits(app, admin, anon, team, monkeypatch):
    """A failed captcha or a refused field is recorded ("rejected", in its own transaction). The refused posts have
    their own company cap (10 x the rate), not the rate of the real submissions: a robot with the public token can
    neither make unlimited Turnstile calls nor shut the form with a few bad posts."""
    calls: list[str] = []
    token = _enable(admin, iRatePerHour=2)["cToken"]  # the refused posts' cap: 10 x 2 (one address: 20)
    _turnstile(app, monkeypatch, calls)
    assert _post(anon, token, key="r1", **{"cf-turnstile-response": "bad"}).status_code == 422
    r = _post(anon, token, key="r2", cEmail="not-an-email", **{"cf-turnstile-response": "good"})
    assert (r.status_code, r.get_json()["field"]) == (422, "cEmail")
    assert _post(anon, token, key="r3").status_code == 422  # no captcha token at all (no Turnstile call)
    assert [o for _k, _h, o in _submissions()] == ["rejected"] * 3
    # the refused posts do not use the company's rate: a real submission still goes through
    assert _post(anon, token, key="ok-1", **{"cf-turnstile-response": "good"}).status_code == 201
    other = {"REMOTE_ADDR": "203.0.113.7"}  # another address (one address stops at 20 posts an hour)
    for i in range(17):  # up to the refused posts' cap of the hour, with the 3 above
        body = {"token": token, "idempotencyKey": f"b{i}", "cEmail": "x@example.com", "cf-turnstile-response": "bad"}
        assert anon.post(PUBLIC, data=body, environ_base=other).status_code == 422
    assert sum(1 for *_x, o in _submissions() if o == "rejected") == 20
    before = len(calls)
    body = {"token": token, "idempotencyKey": "r-last", "cEmail": "y@example.com", "cf-turnstile-response": "good"}
    r = anon.post(PUBLIC, data=body, environ_base={"REMOTE_ADDR": "198.51.100.9"})
    assert (r.status_code, r.get_json()["error"]) == (429, "too_many_attempts")
    assert len(calls) == before  # the 429 made no Turnstile call
    assert len(_web_leads(admin)) == 1


def test_web_form_a_turnstile_outage_is_not_recorded_and_old_rows_are_purged(app, admin, anon, team, monkeypatch):
    from powererp.container import container_of
    from powererp.core import tenant
    from powererp.models.crm_automation import crm_web_submissions as t

    token = _enable(admin)["cToken"]
    _turnstile(app, monkeypatch)
    cid = _company_id()
    with tenant.use(cid), database.unit_of_work() as s:  # a refusal of 40 days ago
        s.execute(
            t.insert().values(company_id=cid, idem_key="old", ip_hash="x", outcome="rejected", created_at=_days_ago(40))
        )

    def down(url, fields, timeout):
        raise TimeoutError()

    monkeypatch.setattr(container_of(app).get("captcha"), "post", down)
    r = _post(anon, token, key="outage", **{"cf-turnstile-response": "good"})
    assert (r.status_code, r.get_json()["error"]) == (503, "captcha_unavailable")
    assert [k for k, _h, _o in _submissions()] == ["old"]  # the outage is not the sender's fault: not recorded
    _turnstile(app, monkeypatch)
    assert _post(anon, token, key="bad", **{"cf-turnstile-response": "bad"}).status_code == 422
    assert [(k, o) for k, _h, o in _submissions()] == [("k:bad", "rejected")]  # the old row went with it


def _days_ago(n):
    from datetime import timedelta

    from powererp.core import clock

    return clock.utcnow() - timedelta(days=n)


def test_web_form_keeps_an_hmac_of_the_address(app, admin, anon, team):
    import hashlib
    import hmac

    token = _enable(admin)["cToken"]
    assert _post(anon, token, key="h1").status_code == 201
    [(_key, ip_hash, _outcome)] = _submissions()
    cid = _company_id()
    plain = hashlib.sha256(f"{cid}:127.0.0.1".encode()).hexdigest()
    keyed = hmac.new(app.secret_key.encode(), f"{cid}:127.0.0.1".encode(), hashlib.sha256).hexdigest()
    assert ip_hash == keyed and ip_hash != plain


def test_web_form_a_retry_of_its_key_skips_the_spent_captcha(app, admin, anon, team, monkeypatch):
    """A Turnstile token works once: a genuine retry (same idempotency key, the token spent) gets the first answer,
    201, not captcha_failed. A post without a key (the key is a hash of its fields) is never looked up before the
    captcha, so nobody learns without a captcha what was sent."""
    token = _enable(admin)["cToken"]
    _turnstile(app, monkeypatch)
    first = _post(anon, token, key="retry-1", **{"cf-turnstile-response": "good"})
    assert first.status_code == 201
    again = _post(anon, token, key="retry-1", **{"cf-turnstile-response": "spent"})
    assert (again.status_code, again.get_json()) == (201, first.get_json())
    assert len(_web_leads(admin)) == 1
    body = {"token": token, "cEmail": "nokey@example.com", "cf-turnstile-response": "good"}
    assert anon.post(PUBLIC, data=body).status_code == 201
    r = anon.post(PUBLIC, data={**body, "cf-turnstile-response": "spent"})
    assert (r.status_code, r.get_json()["error"]) == (422, "captcha_failed")
    assert len(_web_leads(admin, "nokey@example.com")) == 1
    # a key sent by the form never names the key made from the fields: sending that one is no shortcut
    from powererp.core import clock
    from powererp.modules.crm.capture import LIMITS, WebFormService

    values = {f: "" for f in LIMITS} | {"cEmail": "nokey@example.com"}
    fields_key = WebFormService._key_of(values, clock.utcnow().date().isoformat())
    assert any(k == fields_key for k, _h, _o in _submissions())
    r = anon.post(PUBLIC, data={"token": token, "cEmail": "nokey@example.com", "idempotencyKey": fields_key})
    assert (r.status_code, r.get_json()["error"]) == (422, "captcha_failed")


def test_single_tenancy_works_as_before(admin, anon, team):
    assert not config.is_saas()
    _ok(admin.get(f"{API}/settings/assignment"))
    _ok(admin.get(f"{API}/settings/scoring"))
    token = _enable(admin)["cToken"]
    assert _post(anon, token).status_code == 201
    assert len(_web_leads(admin)) == 1


# ------------------------------------------------------------------ plans (SaaS)
def _company_id():
    from powererp.core import tenant

    with database.unit_of_work():
        return tenant.current().company_id


def test_free_plan_has_no_automation_and_its_form_is_404(admin, anon, team, plan_tier):
    token = _enable(admin)["cToken"]
    plan_tier(_company_id(), "FREE")
    for path in ("settings/assignment", "settings/scoring", "settings/web-form"):
        r = admin.get(f"{API}/{path}")
        assert (r.status_code, r.get_json()["error"], r.get_json()["field"]) == (
            403,
            "upgrade_required",
            "crm.advanced",
        ), path
    assert admin.post(f"{API}/assign", json={}).status_code == 403
    assert _post(anon, token).status_code == 404  # the same answer as a wrong token
    # the basic CRM still works, and leads are not assigned nor scored
    lead = _lead(admin)
    assert (lead["cSalesperson"], lead["score"]) == ("", 0)


def test_contacts_full_refuses_with_a_neutral_answer_and_tells_the_owner_once(admin, anon, team, plan_tier):
    token = _enable(admin)["cToken"]
    cid = _company_id()
    plan_tier.publish("TEAM")
    plan_tier(cid, "TEAM", features={"limit.contacts": 10_000})
    used = _ok(admin.get("/api/account/usage"))["limits"]["contacts"]["used"]
    plan_tier(cid, "TEAM", features={"limit.contacts": used})
    r = _post(anon, token, key="full-1")
    assert r.status_code == 200 and r.get_json()["ok"] is False and "directement" in r.get_json()["message"]
    assert _post(anon, token, key="full-2").get_json()["ok"] is False
    assert _web_leads(admin) == []
    with database.session_scope() as s:
        events = s.execute(select(OutboxEvent.payload).where(OutboxEvent.type == "crm.web_lead_refused")).all()
    assert len(events) == 1 and events[0][0]["used"] == used  # once a day, whatever the number of refusals
    assert _ok(admin.get(f"{API}/settings/web-form"))["refused"]["count"] == 2
    # a place freed (a higher limit): the same key now goes through
    plan_tier(cid, "TEAM", features={"limit.contacts": used + 1})
    assert _post(anon, token, key="full-1").status_code == 201
    assert len(_web_leads(admin)) == 1


def test_web_form_tenant_isolation(admin, admin_b, anon, tenants):
    token_a = _enable(admin)["cToken"]
    token_b = _enable(admin_b)["cToken"]
    assert token_a != token_b and token_b.startswith(f"wf_{tenants.b.company_id}_")
    assert _post(anon, token_b, key="same", cEmail="iso@example.com").status_code == 201
    assert _post(anon, token_a, key="same", cEmail="iso@example.com").status_code == 201  # keys are per company
    assert len(_web_leads(admin_b, "iso@example.com")) == 1
    assert len(_web_leads(admin, "iso@example.com")) == 1
    # a token of B with A's company id in front is no token of A
    forged = f"wf_{tenants.a.company_id}_" + token_b.split("_", 2)[2]
    assert _post(anon, forged, key="forged").status_code == 404
    # A's settings never show B's
    assert _ok(admin.get(f"{API}/settings/web-form"))["cToken"] == token_a


def test_web_form_posted_from_a_scoped_session_still_creates_and_finishes(admin, login, team):
    """The public form posted by a browser that also holds the session of a user with record scope "own": the
    assignment gives the lead to a team member, outside that user's scope; the answer is still 201 and the
    submission is finished (the web form reads the new lead without the record scope: LeadService.find_unscoped)."""
    from sqlalchemy import update

    from powererp.models import Role, User

    token = _enable(admin, cTeam="DIRECT")["cToken"]
    _rules(admin)
    rep = login(EDIT)
    name = _username(rep)
    with database.session_scope() as s:
        role_id = s.scalar(select(User.role_id).where(User.username == name))
        s.execute(update(Role).where(Role.id == role_id).values(record_scope="own"))
    r = _post(rep, token, key="scoped-1", cEmail="scoped@example.com")
    assert r.status_code == 201 and r.get_json()["ok"] is True, r.get_json()
    leads = _web_leads(admin, "scoped@example.com")
    assert len(leads) == 1 and leads[0]["cSalesperson"] == team[0] != name
    assert ("k:scoped-1", "created") in [(k, o) for k, _h, o in _submissions()]
    assert _web_leads(rep, "scoped@example.com") == []  # the rep's own scope does not see it
