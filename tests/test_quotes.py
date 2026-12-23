"""Quotes 09A (decision 0041 §4; wave W3 task A): the state machine, the server calculation, the discount approval,
sending (PDF, snapshot, e-mail, links), acceptance and decline (manual and by the public link), revisions, expiry,
the Free quota, the opportunity's quotes, concurrency, isolation and single mode.

QA-02 the quote from an opportunity; QA-06 the money of the client's fixture; QA-07 the discount approval; QA-08
revisions, the old link refused, expiry, both PDFs kept."""

from __future__ import annotations

import hashlib
import re
import threading
import uuid
from datetime import UTC, datetime

import pytest
from conftest import ADMIN_PASSWORD
from sqlalchemy import text

from powererp import database
from powererp.container import container_of
from powererp.core import tenant
from powererp.modules.sales import quotes_api

NOW = datetime(2026, 12, 15, 15, 0, tzinfo=UTC)  # 10:00 in Montréal
DAY = "2026-12-15"
FIXTURE = [{"cProduct": "TUBE-T8", "dQty": "12", "dPrice": "100", "dDiscountPct": "10"}]
BUYER = "buyer@hotel-laurier.ca"


@pytest.fixture(autouse=True)
def _limits():
    quotes_api.LIMITS.clear()  # the public link's limits per address: every test client is 127.0.0.1
    yield
    quotes_api.LIMITS.clear()


@pytest.fixture
def mails(tmp_path, monkeypatch):
    """The quote e-mails, written to a folder (the development transport) instead of being sent."""
    monkeypatch.setenv("ERP_MAIL_FILE_DIR", str(tmp_path))
    monkeypatch.setenv("ERP_ENV", "development")
    monkeypatch.setenv("ERP_PUBLIC_URL", "https://erp.example.test/")
    return tmp_path


def ik():
    return {"Idempotency-Key": str(uuid.uuid4())}


def company_id():
    with database.unit_of_work():
        return tenant.current().company_id


def create(c, lines=None, status=201, **over):
    body = {"cCustomer": "HOTEL-LAURIER", "dDate": DAY, "lines": FIXTURE if lines is None else lines, **over}
    r = c.post("/api/v1/quotes", json=body)
    assert r.status_code == status, r.get_json()
    return r.get_json()


def act(c, q, action, status=200, revision=None, **body):
    rev = q["revision"]["iRevision"] if revision is None else revision
    payload = {"revision": rev, "iVersion": q["iVersion"], **body}
    r = c.post(f"/api/v1/quotes/{q['id']}/{action}", json=payload, headers=ik())
    assert r.status_code == status, (action, r.status_code, r.get_json())
    return r.get_json()


def send(c, q, status=200, **body):
    body.setdefault("recipients", [{"email": BUYER}])
    return act(c, q, "send", status, **body)


def link_tokens(folder):
    """The link tokens of the e-mails written to the folder, oldest first."""
    found = []
    for path in sorted(folder.glob("*.eml"), key=lambda p: p.name):
        raw = path.read_bytes().decode("utf-8", "replace").replace("=\r\n", "").replace("=\n", "")
        found += re.findall(r"/q/(q\d+_[A-Za-z0-9_\-]+)", raw)
    return found


# ---------------------------------------------------------------- QA-06: the server calculation


def test_qa06_the_fixture_of_the_client_is_computed_by_the_server(client, clock):
    clock.set(NOW)
    sent = [{**FIXTURE[0], "dAmount": "1.00"}]  # a client total is never read
    q = create(client, sent, dTotal="5.00", dSubTotal="1.00")
    rev = q["revision"]
    assert (rev["dSubTotal"], rev["dDiscountTotal"], rev["dTaxTotal"], rev["dTotal"]) == (
        "1080.00",
        "120.00",
        "161.73",
        "1241.73",
    )
    assert [(t["cTaxCode"], t["dTax"]) for t in rev["taxes"]] == [("TPS", "54.00"), ("TVQ", "107.73")]
    assert rev["lines"][0]["dAmount"] == "1080.00" and "dCostSnapshot" not in rev["lines"][0]
    assert (q["cStatus"], q["iCurrentRevision"], q["cCurrency"], q["iVersion"]) == ("draft", 1, "CAD", 1)
    assert q["cQuoteNo"].endswith("Q-" + q["cQuoteNo"][-5:]) and q["revisions"][0]["dTotal"] == "1241.73"
    assert client.get(f"/api/v1/quotes/{q['id']}").headers["ETag"] == '"1"'


@pytest.mark.parametrize(
    ("line", "error"),
    [
        ({"dQty": "0"}, {"error": "positive", "field": "lines[0].dQty"}),
        ({"dQty": "-1"}, {"error": "positive", "field": "lines[0].dQty"}),
        ({"dPrice": "-5"}, {"error": "negative", "field": "lines[0].dPrice"}),
        ({"dDiscountPct": "101"}, {"error": "out_of_range", "field": "lines[0].dDiscountPct"}),
        ({"cProduct": "NOPE-ZZ"}, {"error": "unknown_ref", "field": "lines[0].cProduct"}),
    ],
)
def test_qa06_an_invalid_line_is_422_with_its_field(client, line, error):
    r = client.post("/api/v1/quotes", json={"cCustomer": "HOTEL-LAURIER", "lines": [{**FIXTURE[0], **line}]})
    assert r.status_code == 422
    assert {k: v for k, v in r.get_json().items() if k in ("error", "field")} == error


def test_calc_is_lenient_and_saves_nothing(client):
    before = client.get("/api/v1/quotes").get_json()["total"]
    r = client.post(
        "/api/v1/quotes/calc", json={"cCustomer": "HOTEL-LAURIER", "lines": [FIXTURE[0], {**FIXTURE[0], "dQty": "0"}]}
    )
    assert r.status_code == 200, r.get_json()
    out = r.get_json()
    assert out["dTotal"] == "1241.73" and out["warnings"] == ["positive: lines[1].dQty"]
    assert client.get("/api/v1/quotes").get_json()["total"] == before


def test_put_requires_the_version_and_recomputes(client, clock):
    clock.set(NOW)
    q = create(client)
    url = f"/api/v1/quotes/{q['id']}"
    r = client.put(url, json={"lines": [{**FIXTURE[0], "dQty": "1"}]})
    assert (r.status_code, r.get_json()["error"]) == (422, "required")
    r = client.put(url, json={"iVersion": 9, "lines": FIXTURE})
    assert (r.status_code, r.get_json()["error"]) == (409, "stale_version")
    r = client.put(url, json={"lines": [{**FIXTURE[0], "dQty": "1"}]}, headers={"If-Match": '"1"'})
    assert r.status_code == 200, r.get_json()
    q2 = r.get_json()
    assert (q2["iVersion"], q2["revision"]["dSubTotal"], q2["revision"]["iVersion"]) == (2, "90.00", 2)
    # a section and a note count for nothing
    lines = [
        {"cLineType": "section", "cDescription": "Lighting"},
        FIXTURE[0],
        {"cLineType": "note", "cDescription": "x"},
    ]
    q3 = client.put(url, json={"iVersion": 2, "lines": lines}).get_json()
    assert q3["revision"]["dTotal"] == "1241.73" and [ln["dAmount"] for ln in q3["revision"]["lines"]] == [
        "",
        "1080.00",
        "",
    ]


# ---------------------------------------------------------------- QA-07: the discount approval


def test_qa07_discount_approval(client, admin, login, clock, mails):
    clock.set(NOW)
    rep = login(["sales.quotes:view", "sales.quotes:create", "sales.quotes:edit", "sales.quotes:send"])
    at15 = create(rep, [{**FIXTURE[0], "dDiscountPct": "15"}])
    assert at15["revision"]["lApprovalRequired"] is False
    send(rep, at15)  # 15 %: eligible, sent at once

    q = create(rep, [{**FIXTURE[0], "dDiscountPct": "16"}])
    assert q["revision"]["lApprovalRequired"] is True
    err = send(rep, q, 409)
    assert (err["error"], err["detail"]) == ("approval_required", "16")
    q = act(rep, q, "submit")
    assert q["cStatus"] == "pending" and q["revision"]["cApprovalStatus"] == "pending"
    r = client.put(f"/api/v1/quotes/{q['id']}", json={"iVersion": q["iVersion"], "lines": FIXTURE})
    assert (r.status_code, r.get_json()["error"]) == (409, "invalid_state")  # held while pending
    act(rep, q, "approve", 403)  # no approve permission
    approved = act(admin, q, "approve")
    assert approved["cStatus"] == "approved" and approved["revision"]["cApprovedBy"] == "admin"

    # a change of the discount after the approval: stale until approved again
    r = rep.put(
        f"/api/v1/quotes/{q['id']}",
        json={"iVersion": approved["iVersion"], "lines": [{**FIXTURE[0], "dDiscountPct": "18"}]},
    )
    assert r.status_code == 200, r.get_json()
    changed = r.get_json()
    assert changed["cStatus"] == "draft" and changed["revision"]["lApprovalStale"] is True
    assert send(rep, changed, 409)["error"] == "approval_stale"
    again = act(admin, act(rep, changed, "submit"), "approve")
    sent = send(rep, again)
    assert sent["cStatus"] == "sent" and sent["event"]["recipients"] == [BUYER]


def test_the_author_cannot_approve_own_revision_unless_owner(admin, login, clock):
    clock.set(NOW)
    perms = ["sales.quotes:view", "sales.quotes:create", "sales.quotes:edit", "sales.quotes:approve"]
    manager = login(perms)
    q = act(manager, create(manager, [{**FIXTURE[0], "dDiscountPct": "20"}]), "submit")
    assert act(manager, q, "approve", 403)["error"] == "self_approval"
    assert act(admin, q, "approve")["cStatus"] == "approved"
    # the administrator approves its own
    q = act(admin, create(admin, [{**FIXTURE[0], "dDiscountPct": "20"}]), "submit")
    assert act(admin, q, "approve")["cStatus"] == "approved"


def test_the_actions_require_an_idempotency_key_and_replay(client, clock):
    clock.set(NOW)
    q = create(client, [{**FIXTURE[0], "dDiscountPct": "20"}])
    url = f"/api/v1/quotes/{q['id']}/submit"
    r = client.post(url, json={"revision": 1, "iVersion": 1})
    assert (r.status_code, r.get_json()["field"]) == (422, "Idempotency-Key")
    key = ik()
    first = client.post(url, json={"revision": 1, "iVersion": 1}, headers=key)
    again = client.post(url, json={"revision": 1, "iVersion": 1}, headers=key)
    assert first.status_code == again.status_code == 200 and first.get_json() == again.get_json()


# ---------------------------------------------------------------- sending, acceptance and the public link


def test_send_stores_the_pdf_and_the_link_accepts_once(client, anon, clock, mails):
    clock.set(NOW)
    q = create(client)
    sent = send(client, q, message="Bonjour")
    rev = sent["revision"]
    assert sent["cStatus"] == "sent" and rev["hasPdf"] and len(rev["cPdfSha256"]) == 64
    pdf = client.get(f"/api/v1/quotes/{q['id']}/revisions/1/pdf")
    assert pdf.status_code == 200 and pdf.mimetype == "application/pdf"
    assert hashlib.sha256(pdf.data).hexdigest() == rev["cPdfSha256"]
    (token,) = link_tokens(mails)
    with database.engine.connect() as con:  # only the token's hash is stored
        hashes = con.execute(text("SELECT token_hash FROM sales_quote_links")).scalars().all()
    assert hashlib.sha256(token.encode()).hexdigest() in hashes and token not in hashes
    page = anon.get(f"/q/{token}")
    assert page.status_code == 200 and "1\u00a0241,73\u00a0$" in page.get_data(as_text=True)
    assert "$1,241.73" in anon.get(f"/q/{token}?lang=en").get_data(as_text=True)
    r = anon.post(f"/q/{token}/accept", json={"typedName": "Paul Roy"})
    assert (r.status_code, r.get_json()["field"]) == (422, "acceptTerms")
    r = anon.post(f"/q/{token}/accept", json={"typedName": "Paul Roy", "acceptTerms": True})
    assert r.status_code == 200 and r.get_json()["status"] == "accepted"
    r = anon.post(f"/q/{token}/accept", json={"typedName": "Paul Roy", "acceptTerms": True})
    assert r.status_code == 200 and r.get_json()["replayed"] is True
    events = client.get(f"/api/v1/quotes/{q['id']}/events").get_json()["items"]
    kinds = [e["cKind"] for e in events]
    assert kinds.count("accepted") == 1 and kinds[0] == "sent" and "viewed" in kinds
    accepted = next(e for e in events if e["cKind"] == "accepted")
    assert accepted["cActorKind"] == "link" and accepted["cActor"] == BUYER and accepted["lIpHash"]
    assert len(accepted["cTermsHash"]) == 64 and accepted["detail"]["typedName"] == "Paul Roy"
    assert anon.get("/q/q1_nothing").status_code == 404


def test_manual_acceptance_needs_evidence_and_is_idempotent(client, clock):
    clock.set(NOW)
    q = send(client, create(client), manual=True, recipients=[])
    assert q["cStatus"] == "sent" and q["event"]["recipients"] == []
    err = act(client, q, "accept", 422, acceptedBy="Paul Roy")
    assert (err["error"], err["field"]) == ("required", "evidence")
    att = client.post(
        f"/api/v1/quotes/{q['id']}/attachments", json={"filename": "po.pdf", "contentBase64": "JVBERi0xLjQ="}
    )
    assert att.status_code == 201, att.get_json()
    done = act(client, q, "accept", acceptedBy="Paul Roy", evidenceAttachmentId=att.get_json()["id"])
    assert done["cStatus"] == "accepted" and done["revision"]["cAcceptMethod"] == "manual"
    assert act(client, q, "accept", acceptedBy="X", evidenceNote="again")["replayed"] is True
    assert act(client, done, "revise", 409)["error"] == "invalid_state"  # accepted: terminal


def test_decline_with_reason(client, clock):
    clock.set(NOW)
    q = send(client, create(client), manual=True, recipients=[])
    assert act(client, q, "decline", 422)["field"] == "reason"
    assert act(client, q, "decline", reason="Too expensive")["cStatus"] == "declined"


def test_send_without_mail_settings_is_503(client, clock, monkeypatch):
    clock.set(NOW)
    monkeypatch.delenv("ERP_MAIL_FILE_DIR", raising=False)
    q = create(client)
    assert send(client, q, 503)["error"] == "mail_not_configured"
    assert client.get(f"/api/v1/quotes/{q['id']}").get_json()["cStatus"] == "draft"


def test_the_links_use_erp_public_url_never_the_host_header(client, clock, mails):
    clock.set(NOW)
    q = create(client)
    r = client.post(
        f"/api/v1/quotes/{q['id']}/send",
        json={"revision": 1, "iVersion": q["iVersion"], "recipients": [{"email": BUYER}]},
        headers={**ik(), "Host": "evil.example.com"},
    )
    assert r.status_code == 200, r.get_json()
    raw = next(mails.glob("*.eml")).read_bytes().decode("utf-8", "replace").replace("=\r\n", "").replace("=\n", "")
    assert "https://erp.example.test/q/q" in raw and "evil.example.com" not in raw


def test_send_with_links_without_erp_public_url_is_503_and_writes_nothing(client, clock, mails, monkeypatch):
    clock.set(NOW)
    monkeypatch.delenv("ERP_PUBLIC_URL")
    q = create(client)
    err = send(client, q, 503)
    assert (err["error"], err["detail"]) == ("mail_not_configured", "ERP_PUBLIC_URL")
    got = client.get(f"/api/v1/quotes/{q['id']}").get_json()
    assert got["cStatus"] == "draft" and not got["revision"]["hasPdf"] and list(mails.glob("*.eml")) == []
    with database.engine.connect() as con:
        assert con.execute(text("SELECT count(*) FROM sales_quote_links")).scalar_one() == 0
    assert send(client, q, manual=True, recipients=[])["cStatus"] == "sent"  # no link: no address needed


def test_the_language_switch_works_after_a_form_post(client, anon, clock, mails):
    clock.set(NOW)
    send(client, create(client))
    (token,) = link_tokens(mails)
    for action, body in (("decline", {"lang": "fr"}), ("accept", {"typedName": "Paul Roy", "lang": "fr"})):
        page = anon.post(f"/q/{token}/{action}", data=body).get_data(as_text=True)  # 422: the form shown again
        (href,) = re.findall(r'<a href="([^"]+)" lang="en"', page)
        assert href == f"/q/{token}?lang=en"
        assert anon.get(href).status_code == 200
    page = anon.post(f"/q/{token}/accept", data={"typedName": "Paul Roy", "acceptTerms": "true", "lang": "fr"})
    assert page.status_code == 200
    (href,) = re.findall(r'<a href="([^"]+)" lang="en"', page.get_data(as_text=True))
    assert anon.get(href).status_code == 200


# ---------------------------------------------------------------- QA-08: revisions and expiry


def test_revise_keeps_lines_of_an_archived_product_and_an_inactive_customer(client, clock, mails):
    clock.set(NOW)
    q = send(client, create(client, dValidUntil="2026-12-31"))
    before = q["revision"]
    with database.engine.begin() as con:
        con.execute(text("UPDATE products SET status = 'discontinued' WHERE code = 'TUBE-T8'"))
        con.execute(text("UPDATE customers SET active = false WHERE code = 'HOTEL-LAURIER'"))
    r2 = act(client, q, "revise", 201)
    rev = r2["revision"]
    assert (rev["iRevision"], rev["cStatus"]) == (2, "draft")
    assert (rev["dSubTotal"], rev["dTaxTotal"], rev["dTotal"]) == (
        before["dSubTotal"],
        before["dTaxTotal"],
        before["dTotal"],
    )
    keys = ("cProduct", "dQty", "dPrice", "dDiscountPct", "dAmount", "cPriceSource", "taxes")
    assert [{k: ln[k] for k in keys} for ln in rev["lines"]] == [{k: ln[k] for k in keys} for ln in before["lines"]]


def test_qa08_revise_old_link_refused_expiry_and_both_pdfs(app, client, anon, clock, mails):
    clock.set(NOW)
    q = send(client, create(client, dValidUntil="2026-12-31"))
    (r1_token,) = link_tokens(mails)
    r2 = act(client, q, "revise", 201)
    assert (r2["iCurrentRevision"], r2["cStatus"], r2["revision"]["cStatus"]) == (2, "draft", "draft")
    assert [r["cStatus"] for r in r2["revisions"]] == ["superseded", "draft"]
    r = anon.post(f"/q/{r1_token}/accept", json={"typedName": "Paul Roy", "acceptTerms": True})
    assert (r.status_code, r.get_json()["error"]) == (409, "revision_superseded")
    assert "remplac" in anon.get(f"/q/{r1_token}").get_data(as_text=True)
    assert act(client, r2, "accept", 409, revision=1, acceptedBy="x", evidenceNote="y")["error"] == (
        "revision_superseded"
    )

    sent2 = send(client, r2)
    r2_token = link_tokens(mails)[-1]
    assert sent2["revision"]["dValidUntil"] == "2026-12-31"  # revised the same day: the validity is kept
    clock.set(datetime(2027, 1, 1, 4, 59, tzinfo=UTC))  # still 2026-12-31 in Montréal: open
    assert anon.get(f"/q/{r2_token}").status_code == 200
    clock.set(datetime(2027, 1, 1, 15, 0, tzinfo=UTC))
    r = anon.post(f"/q/{r2_token}/accept", json={"typedName": "Paul Roy", "acceptTerms": True})
    assert (r.status_code, r.get_json()["error"]) == (409, "quote_expired")
    assert act(client, sent2, "accept", 409, acceptedBy="x", evidenceNote="y")["error"] == "quote_expired"
    # the nightly job marks it expired and revokes its links
    with database.unit_of_work(), tenant.use(company_id()):
        assert container_of(app).get("quotes").expire_due() == 1
    got = client.get(f"/api/v1/quotes/{q['id']}").get_json()
    assert (got["cStatus"], got["revision"]["cStatus"]) == ("expired", "expired")
    for n in (1, 2):  # both PDFs, as stored
        pdf = client.get(f"/api/v1/quotes/{q['id']}/revisions/{n}/pdf")
        assert pdf.status_code == 200 and pdf.data.startswith(b"%PDF")
    draft_pdf = client.get(f"/api/v1/quotes/{q['id']}/revisions/2/pdf?draft=1")
    assert draft_pdf.status_code == 200 and b'<div class="watermark">BROUILLON</div>' in draft_pdf.data


# ---------------------------------------------------------------- QA-02: the quote of an opportunity


def test_qa02_a_quote_from_an_opportunity_inherits_and_both_records_link(client, clock):
    clock.set(NOW)
    crm = "/api/v1/crm"
    r = client.post(
        f"{crm}/leads", json={"cName": "Lighting renewal", "cType": "opportunity", "cCustomer": "HOTEL-LAURIER"}
    )
    assert r.status_code == 201, r.get_json()
    lead = r.get_json()
    q = create(client, iOpportunity=lead["iNo"], cCustomer="")
    assert (q["iOpportunity"], q["cCustomer"], q["cCurrency"], q["cLang"]) == (
        lead["iNo"],
        "HOTEL-LAURIER",
        "CAD",
        "fr",
    )
    assert q["cSalesperson"] == (lead.get("cSalesperson") or q["cSalesperson"])
    found = client.get(f"{crm}/leads/{lead['iNo']}/quotes").get_json()
    assert [i["id"] for i in found["items"]] == [q["id"]]
    # the lead form's "Create quote" button sends only these two fields (static/js/screens/crm-quotes.js quoteBody)
    bare = client.post("/api/v1/quotes", json={"iOpportunity": lead["iNo"], "cCustomer": "HOTEL-LAURIER"})
    assert bare.status_code == 201, bare.get_json()
    assert (bare.get_json()["iOpportunity"], bare.get_json()["cStatus"]) == (lead["iNo"], "draft")
    assert create(client, iOpportunity=999999, status=422)["field"] == "iOpportunity"


def test_qa02_chained_lead_follow_up_overdue_qualify_quote(admin, login, clock):
    """QA-02 as written in the client's test plan: create a lead, assign a follow-up, advance the clock, qualify it
    and create a quote. Expected: the assignee sees an overdue task; the quote inherits the right customer and
    currency; both records link to each other."""
    from datetime import timedelta

    clock.set(NOW)
    crm, activities = "/api/v1/crm", "/api/v1/activities"
    assert admin.post(f"{crm}/teams", json={"cCode": "QA02", "cDescFR": "QA-02", "members": []}).status_code == 201
    r = admin.post(f"{crm}/stages", json={"cCode": "QA02NEW", "cTeam": "QA02", "iSeq": 10, "dDefaultProbability": "10"})
    assert r.status_code == 201, r.get_json()
    rep = login(
        [
            "crm.pipeline:view",
            "crm.pipeline:create",
            "crm.pipeline:edit",
            "crm.pipeline:convert",
            "crm.activities:view",
            "crm.activities:edit",
            "sales.quotes:view",
            "sales.quotes:create",
        ]
    )
    me = rep.get("/api/auth/me").get_json()["username"]

    # 1. a lead (in US dollars)
    r = admin.post(f"{crm}/leads", json={"cName": "QA-02 lighting", "cTeam": "QA02", "cCurrency": "USD"})
    assert r.status_code == 201, r.get_json()
    lead = r.get_json()
    no = lead["iNo"]
    assert (lead["cType"], lead["cCurrency"]) == ("lead", "USD")

    # 2. a follow-up assigned to the rep, due tomorrow
    due = (clock.today() + timedelta(days=1)).isoformat()
    r = admin.post(
        f"{crm}/leads/{no}/activities",
        json={"cType": "CALL", "cSummary": "Call back", "cAssignedUser": me, "dDeadline": due},
    )
    assert r.status_code == 201, r.get_json()
    act = r.get_json()
    assert rep.get(f"{activities}?due=overdue").get_json()["items"] == []

    # 3. the clock moves on: the assignee sees an overdue task
    clock.advance(days=3)
    overdue = rep.get(f"{activities}?due=overdue").get_json()
    assert [(a["id"], a["cState"]) for a in overdue["items"]] == [(act["id"], "overdue")]
    assert overdue["counts"]["overdue"] == 1 and overdue["items"][0]["record"]["iNo"] == no

    # 4. qualified, for the customer
    r = rep.post(f"{crm}/leads/{no}/convert", json={"cSalesperson": me, "cCustomer": "HOTEL-LAURIER"})
    assert r.status_code == 200, r.get_json()
    opp = r.get_json()
    assert (opp["iNo"], opp["cType"], opp["cCustomer"]) == (no, "opportunity", "HOTEL-LAURIER")

    # 5. a quote from the opportunity (the lead form's "Create quote": no customer typed)
    r = rep.post("/api/v1/quotes", json={"iOpportunity": no, "lines": FIXTURE})
    assert r.status_code == 201, r.get_json()
    q = r.get_json()
    assert (q["cCustomer"], q["cCurrency"], q["iOpportunity"], q["cSalesperson"]) == ("HOTEL-LAURIER", "USD", no, me)

    # both records link to each other: the quote names the opportunity, the opportunity lists the quote
    assert rep.get(f"/api/v1/quotes/{q['id']}").get_json()["iOpportunity"] == no
    assert [i["id"] for i in rep.get(f"{crm}/leads/{no}/quotes").get_json()["items"]] == [q["id"]]


# ---------------------------------------------------------------- the Free quota and single mode


def test_free_quota_eleventh_quote_refused_and_delete_gives_nothing_back(app, clock, plan_tier):
    clock.set(NOW)
    c = app.test_client()
    assert c.post("/api/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD}).status_code == 200
    cid = company_id()
    plan_tier.publish("TEAM")
    plan_tier(cid, "FREE")
    made = [create(c) for _ in range(10)]
    r = c.delete(f"/api/v1/quotes/{made[0]['id']}")
    assert r.status_code == 200, r.get_json()
    r = c.post("/api/v1/quotes", json={"cCustomer": "HOTEL-LAURIER", "lines": FIXTURE})
    assert (r.status_code, r.get_json()["error"]) == (409, "quota_exhausted")
    # Free has no approvals: a 30 % discount is sent without one; submit is closed by the plan
    q = made[1]
    assert c.post(f"/api/v1/quotes/{q['id']}/submit", json={"revision": 1}, headers=ik()).status_code == 403


def test_single_mode_has_no_quota(client, clock):
    clock.set(NOW)
    for _ in range(11):
        create(client)


# ---------------------------------------------------------------- concurrency and isolation


def test_two_accepts_at_once_record_one_event(app, client, clock, mails):
    clock.set(NOW)
    q = send(client, create(client))
    (token,) = link_tokens(mails)
    results = []

    def accept():
        c = app.test_client()
        r = c.post(f"/q/{token}/accept", json={"typedName": "Paul Roy", "acceptTerms": True})
        results.append((r.status_code, r.get_json().get("replayed")))

    threads = [threading.Thread(target=accept) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == [(200, False), (200, True)]
    kinds = [e["cKind"] for e in client.get(f"/api/v1/quotes/{q['id']}/events").get_json()["items"]]
    assert kinds.count("accepted") == 1


def test_another_tenant_sees_nothing(client, admin_b, clock):
    clock.set(NOW)
    q = create(client)
    assert admin_b.get(f"/api/v1/quotes/{q['id']}").status_code == 404
    assert q["id"] not in [i["id"] for i in admin_b.get("/api/v1/quotes").get_json()["items"]]


def test_record_scope_own_hides_the_others(admin, login, clock):
    clock.set(NOW)
    q = create(admin)
    rep = login(["sales.quotes:view", "sales.quotes:create"])
    with database.engine.begin() as con:
        con.execute(text("UPDATE roles SET record_scope = 'own' WHERE code = 'R1'"))
    assert rep.get(f"/api/v1/quotes/{q['id']}").status_code == 404
    mine = create(rep)
    assert [i["id"] for i in rep.get("/api/v1/quotes").get_json()["items"]] == [mine["id"]]


def test_the_buyer_page_form_post_accepts(client, anon, clock, mails):
    clock.set(NOW)
    q = send(client, create(client))
    (token,) = link_tokens(mails)
    r = anon.post(f"/q/{token}/accept", data={"typedName": "Paul Roy", "lang": "en"})
    assert r.status_code == 422 and "Tick the terms box" in r.get_data(as_text=True)
    r = anon.post(f"/q/{token}/accept", data={"typedName": "Paul Roy", "acceptTerms": "true", "lang": "en"})
    assert r.status_code == 200 and "Thank you" in r.get_data(as_text=True)
    assert client.get(f"/api/v1/quotes/{q['id']}").get_json()["revision"]["cAcceptMethod"] == "link"


def test_free_sends_without_links(app, clock, plan_tier, mails):
    clock.set(NOW)
    c = app.test_client()
    assert c.post("/api/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD}).status_code == 200
    plan_tier(company_id(), "FREE")
    sent = send(c, create(c, [{**FIXTURE[0], "dDiscountPct": "30"}]))  # no approvals on Free: sent as is
    assert sent["cStatus"] == "sent" and sent["event"]["lLinks"] is False
    assert link_tokens(mails) == []
    assert len(list(mails.glob("*.eml"))) == 1
    assert c.get("/api/v1/sales/settings").get_json()["lLinksFeature"] is False


# ---------------------------------------------------------------- the links feature (sales.quote_links, Team and up)


@pytest.mark.parametrize(("tier", "trial"), [("TEAM", False), ("BUSINESS", True)])
def test_team_and_a_business_trial_send_acceptance_links(app, anon, clock, plan_tier, mails, tier, trial):
    """0041 §4.5 / §12: the per-recipient links are the released feature sales.quote_links (09A, Team and up), not
    the customer portal (sales.portal, module 11, unreleased): a sent quote has a link that accepts."""
    from powererp.core import capabilities

    clock.set(NOW)
    c = app.test_client()
    assert c.post("/api/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD}).status_code == 200
    cid = company_id()
    plan_tier(cid, tier, trial=trial)
    assert c.get("/api/v1/sales/settings").get_json()["lLinksFeature"] is True
    q = create(c)
    sent = send(c, q)
    assert sent["cStatus"] == "sent" and sent["event"]["lLinks"] is True
    with database.engine.connect() as con:
        links = con.execute(
            text("SELECT count(*) FROM sales_quote_links WHERE revision_id = :r"), {"r": sent["revision"]["id"]}
        ).scalar()
    assert links == 1
    (token,) = link_tokens(mails)
    assert token.startswith(f"q{cid}_")
    r = anon.post(f"/q/{token}/accept", json={"typedName": "Paul Roy", "acceptTerms": True})
    assert r.status_code == 200 and r.get_json()["status"] == "accepted", r.get_json()
    assert c.get(f"/api/v1/quotes/{q['id']}").get_json()["cStatus"] == "accepted"
    with app.app_context(), database.unit_of_work():
        assert capabilities.allows(cid, "sales.quote_links") is True
        assert capabilities.allows(cid, "sales.portal") is False  # the portal itself is still unreleased


def test_migration_0066_adds_the_links_to_frozen_versions_and_trial_snapshots(app, clock, plan_tier, mails):
    """A database seeded before sales.quote_links existed: its published versions already have v2 features, so the
    seed leaves them; migration 0066 adds the feature to the TEAM+ versions that grant sales.quotes and to the
    trial snapshots. Free gets nothing."""
    import importlib.util
    from pathlib import Path

    from conftest import set_tier_value

    clock.set(NOW)
    c = app.test_client()
    assert c.post("/api/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD}).status_code == 200
    cid = company_id()
    plan_tier(cid, "BUSINESS", trial=True)
    set_tier_value(cid, "sales.quotes", None)  # the trial's features snapshot (what the trial service writes)
    with database.engine.begin() as con:  # back to a database of before the feature
        con.execute(
            text(
                "UPDATE account_subscriptions SET features = features - 'sales.quote_links' WHERE features IS NOT NULL"
            )
        )
        con.execute(text("DELETE FROM plan_features WHERE feature_key = 'sales.quote_links'"))
    assert c.get("/api/v1/sales/settings").get_json()["lLinksFeature"] is False
    path = Path(__file__).resolve().parents[1] / "migrations" / "versions" / "0066_quote_links_feature.py"
    spec = importlib.util.spec_from_file_location("migration_0066", path)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    with database.engine.begin() as con:
        for sql in migration.UPGRADE:
            con.execute(text(sql))
        rows = con.execute(text("SELECT count(*) FROM plan_features WHERE feature_key = 'sales.quote_links'")).scalar()
        for sql in migration.UPGRADE:  # a second run adds nothing
            con.execute(text(sql))
        again = con.execute(text("SELECT count(*) FROM plan_features WHERE feature_key = 'sales.quote_links'")).scalar()
        assert rows == again > 0
        free = con.execute(
            text(
                "SELECT count(*) FROM plan_features f JOIN plan_versions v ON v.id = f.plan_version_id "
                "JOIN plans p ON p.id = v.plan_id WHERE p.code = 'FREE' AND f.feature_key = 'sales.quote_links'"
            )
        ).scalar()
        team = con.execute(
            text(
                "SELECT count(*) FROM plan_features f JOIN plan_versions v ON v.id = f.plan_version_id "
                "JOIN plans p ON p.id = v.plan_id WHERE p.code = 'TEAM' AND v.status = 'published' "
                "AND f.feature_key = 'sales.quote_links'"
            )
        ).scalar()
        snapshot = con.execute(
            text(
                "SELECT features ? 'sales.quote_links' FROM account_subscriptions WHERE company_id = :c "
                "AND kind = 'trial' AND status = 'trialing'"
            ),
            {"c": cid},
        ).scalar()
    assert (free, team, snapshot) == (0, 1, True)
    assert c.get("/api/v1/sales/settings").get_json()["lLinksFeature"] is True
    sent = send(c, create(c))
    assert sent["event"]["lLinks"] is True and len(link_tokens(mails)) == 1
    # the downgrade takes the feature away everywhere; a new upgrade puts it back
    with database.engine.begin() as con:
        for sql in migration.DOWNGRADE:
            con.execute(text(sql))
        left = con.execute(
            text(
                "SELECT (SELECT count(*) FROM catalog_features WHERE key = 'sales.quote_links') + (SELECT count(*) "
                "FROM plan_features WHERE feature_key = 'sales.quote_links') + (SELECT count(*) FROM "
                "account_subscriptions WHERE features ? 'sales.quote_links')"
            )
        ).scalar()
        assert left == 0
        for sql in migration.UPGRADE:
            con.execute(text(sql))
    assert c.get("/api/v1/sales/settings").get_json()["lLinksFeature"] is True


def test_links_stop_when_the_plan_loses_the_feature_even_in_the_read_window(app, anon, clock, plan_tier, mails):
    """0041 §12.1: when the links feature ends (here Team -> Free, inside the read window of the old tier) the
    public link answers 404 link_invalid on view and accept; the link and the history stay; back on Team it works."""
    clock.set(NOW)
    c = app.test_client()
    assert c.post("/api/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD}).status_code == 200
    cid = company_id()
    plan_tier(cid, "TEAM")
    q = send(c, create(c))
    (token,) = link_tokens(mails)
    clock.advance(hours=1)
    plan_tier(cid, "FREE")
    r = anon.get(f"/q/{token}")
    assert r.status_code == 404
    r = anon.post(f"/q/{token}/accept", json={"typedName": "Paul Roy", "acceptTerms": True})
    assert (r.status_code, r.get_json()["error"]) == (404, "link_invalid")
    assert c.get(f"/api/v1/quotes/{q['id']}").get_json()["cStatus"] == "sent"
    with database.engine.connect() as con:
        n = con.execute(
            text("SELECT count(*) FROM sales_quote_links WHERE revision_id = :r"), {"r": q["revision"]["id"]}
        ).scalar()
        assert n == 1
    plan_tier(cid, "TEAM")
    r = anon.post(f"/q/{token}/accept", json={"typedName": "Paul Roy", "acceptTerms": True})
    assert r.status_code == 200 and r.get_json()["status"] == "accepted", r.get_json()
