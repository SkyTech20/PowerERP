"""The terms of service and the privacy policy (docs/decisions/0038 section 4b and 7, §8 test 9): the drafts loaded at
start-up, the sanitizer, publishing, the public texts, the acceptances, the gate and the evidence kept."""

from datetime import UTC, datetime, timedelta
from email import message_from_bytes
from email.policy import default as email_policy

import pytest
from sqlalchemy import delete, insert, select, update
from sqlalchemy.exc import IntegrityError

from powererp import database
from powererp.core import legal_html
from powererp.models import PolicyAcceptance, PolicyVersion, User

POLICIES = "/api/platform/policies"
CLEAN = {"contentFr": "<h1>Conditions</h1><p>En vigueur le [EFFECTIVE DATE].</p>", "contentEn": "<h1>Terms</h1>"}


def make_operator(username="admin"):
    with database.session_scope() as s:
        s.execute(update(User).where(User.username == username).values(platform_role="operator"))


@pytest.fixture
def operator(admin):
    """The administrator, made a platform operator."""
    make_operator()
    return admin


def versions(policy):
    return f"{POLICIES}/{policy}/versions"


def fill_draft(op, policy="terms", version=1, **body):
    r = op.put(f"{versions(policy)}/{version}", json={**CLEAN, **body})
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def publish(op, policy="terms", version=1, **body):
    return op.post(f"{versions(policy)}/{version}/publish", json=body)


def publish_both(op):
    """Version 1 of both policies published (clean texts), in effect at once."""
    for policy in ("terms", "privacy"):
        fill_draft(op, policy)
        r = publish(op, policy)
        assert r.status_code == 200, r.get_json()


def acceptances(user_id=None):
    with database.session_scope() as s:
        q = select(PolicyAcceptance.policy, PolicyAcceptance.version, PolicyAcceptance.source)
        if user_id is not None:
            q = q.where(PolicyAcceptance.user_id == user_id)
        return [tuple(r) for r in s.execute(q.order_by(PolicyAcceptance.id))]


def user_id(username):
    with database.session_scope() as s:
        return s.scalar(select(User.id).where(User.username == username))


def account_of(username):
    with database.session_scope() as s:
        return s.scalar(select(User.account_id).where(User.username == username))


# ------------------------------------------------------------------ start-up drafts
def test_the_drafts_are_version_1_and_nothing_is_published(operator, anon, app):
    from powererp.container import container_of
    from powererp.modules.legal import seed_texts

    listed = operator.get(POLICIES).get_json()
    assert [p["policy"] for p in listed] == ["terms", "privacy"]
    for p in listed:
        assert p["draft"] == {"version": 1} and p["current"] is None and p["scheduled"] is None and p["history"] == []
    v = operator.get(f"{versions('privacy')}/1").get_json()
    assert v["status"] == "draft" and "Loi 25" in v["contentFr"] and "Law 25" in v["contentEn"]
    assert "[PRIVACY OFFICER]" in v["contentFr"] and "[EFFECTIVE DATE]" in v["contentEn"]
    assert anon.get("/api/legal/terms").status_code == 404  # nothing published
    # loading again never writes over a policy that has a version
    texts = seed_texts()
    assert all(texts[(p, loc)] for p in ("terms", "privacy") for loc in ("fr", "en"))
    with database.unit_of_work():
        assert container_of(app).get("legal").seed(texts) == []


# ------------------------------------------------------------------ sanitizer
def test_the_sanitizer_keeps_the_allowlist_only():
    dirty = (
        '<h1 onclick="x()">T</h1><script>alert(1)</script><style>p{}</style><p style="color:red">a <b>b</b>'
        '<a href="javascript:alert(1)">j</a> <a href="https://x.ca" onmouseover="y()">h</a> '
        '<a href="mailto:a@b.ca">m</a><img src="x" onerror="z()"><iframe src="https://evil"></iframe></p>'
        "<table><tr><td>c</td></tr></table><!-- comment -->"
    )
    out = legal_html.sanitize(dirty)
    for bad in ("<script", "alert(1)", "onclick", "onmouseover", "onerror", "javascript:", "<img", "<iframe", "style"):
        assert bad not in out, bad
    assert "<h1>T</h1>" in out and "<b>" not in out and "a b" in out and "comment" not in out
    assert 'href="https://x.ca"' in out and 'href="mailto:a@b.ca"' in out and "<td>c</td>" in out


def test_the_sanitizer_never_raises(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("broken")

    monkeypatch.setattr(legal_html.nh3, "clean", boom)
    assert legal_html.sanitize("<script>x</script>") == "<p>&lt;script&gt;x&lt;/script&gt;</p>"


def test_placeholders_and_the_effective_date():
    text = "<p>[LEGAL NAME] [EFFECTIVE DATE] [ADDRESS] [LEGAL NAME] <a>[x]</a></p>"
    assert legal_html.placeholders(text) == ["[LEGAL NAME]", "[ADDRESS]", "[x]"]
    day = datetime(2027, 3, 1).date()
    assert legal_html.with_effective_date("le [EFFECTIVE DATE]", day, "fr") == "le 1er mars 2027"
    assert legal_html.with_effective_date("on [EFFECTIVE DATE]", day, "en") == "on March 1, 2027"
    assert legal_html.date_text(datetime(2027, 8, 15).date(), "fr") == "15 août 2027"


# ------------------------------------------------------------------ the operator
def test_only_the_operator_reaches_the_policy_routes(admin, client, login):
    assert admin.get(POLICIES).status_code == 403  # an account administrator is not the operator
    assert client.get(POLICIES).status_code == 403  # the API key
    assert login(["sales.invoices:view"]).get(POLICIES).status_code == 403
    make_operator()
    assert admin.get(POLICIES).status_code == 200


def test_one_draft_per_policy_and_a_published_version_is_never_changed(operator):
    assert operator.post(versions("terms"), json=CLEAN).get_json() == {"error": "draft_exists"}
    assert operator.get(f"{versions('terms')}/9").status_code == 404
    assert operator.put(f"{versions('terms')}/1", json={"contentFr": 5}).get_json() == {
        "error": "invalid_value",
        "field": "contentFr",
    }
    # only the field sent changes
    fill_draft(operator)
    r = operator.put(f"{versions('terms')}/1", json={"contentEn": "<h1>Terms of service</h1>"})
    assert r.get_json()["contentFr"] == CLEAN["contentFr"] and r.get_json()["contentEn"] == "<h1>Terms of service</h1>"
    assert publish(operator).status_code == 200
    assert operator.put(f"{versions('terms')}/1", json=CLEAN).get_json() == {"error": "published"}
    assert operator.delete(f"{versions('terms')}/1").get_json() == {"error": "published"}
    # a new version is the next number; a draft can be deleted
    r = operator.post(versions("terms"), json=CLEAN)
    assert r.status_code == 201 and r.get_json()["version"] == 2 and r.get_json()["status"] == "draft"
    assert operator.delete(f"{versions('terms')}/2").status_code == 204
    assert operator.get(f"{versions('terms')}/2").status_code == 404


def test_publish_needs_both_texts_and_confirms_the_placeholders(operator, anon):
    r = operator.put(f"{versions('terms')}/1", json={"contentEn": "  "})
    assert r.status_code == 200
    assert publish(operator).get_json() == {"error": "required", "field": "contentEn"}
    operator.put(f"{versions('terms')}/1", json={"contentEn": "<h1>Terms</h1><p>[LEGAL NAME], [DISTRICT]</p>"})
    r = publish(operator)
    assert r.status_code == 409
    body = r.get_json()
    assert body["error"] == "placeholders_left" and "[LEGAL NAME]" in body["detail"] and "[DISTRICT]" in body["detail"]
    assert "[EFFECTIVE DATE]" not in body["detail"]
    r = publish(operator, confirmPlaceholders=True)
    assert r.status_code == 200, r.get_json()
    v = r.get_json()
    assert v["status"] == "published" and v["publishedBy"] == "admin" and v["notified"] == 0  # the first version
    assert "[EFFECTIVE DATE]" not in v["contentFr"] and "[LEGAL NAME]" in v["contentEn"]
    at = datetime.fromisoformat(v["effectiveAt"].replace("Z", "+00:00"))
    assert abs(datetime.now(UTC) - at) < timedelta(minutes=5)  # the first version: at once
    # the public text, current version, French by default and for an unknown language
    for q in ("", "?locale=xx", "?locale=fr"):
        r = anon.get("/api/legal/terms" + q)
        assert r.status_code == 200 and r.get_json()["locale"] == "fr" and r.get_json()["version"] == 1
    en = anon.get("/api/legal/terms?locale=en&version=1").get_json()
    assert en["locale"] == "en" and en["content"].startswith("<h1>Terms</h1>") and en["effectiveAt"] == v["effectiveAt"]
    assert anon.get("/api/legal/terms?version=7").status_code == 404
    assert anon.get("/api/legal/terms?version=x").get_json() == {"error": "invalid_value", "field": "version"}
    assert anon.get("/api/legal/privacy").status_code == 404  # still a draft
    listed = {p["policy"]: p for p in operator.get(POLICIES).get_json()}
    assert listed["terms"]["current"] == {"version": 1, "effectiveAt": v["effectiveAt"]}
    assert listed["terms"]["draft"] is None and listed["terms"]["history"][0]["version"] == 1


def test_the_text_is_sanitized_on_publish_and_on_serve(operator, anon):
    fill_draft(operator, contentFr='<p onclick="x()">Oui<script>alert(1)</script><a href="javascript:x">l</a></p>')
    v = publish(operator).get_json()
    assert v["contentFr"] == '<p>Oui<a rel="noopener noreferrer">l</a></p>'
    # a text written in the table by other means is cleaned again when served
    with database.session_scope() as s:
        s.execute(
            update(PolicyVersion)
            .where(PolicyVersion.policy == "terms", PolicyVersion.locale == "fr")
            .values(content='<p>a</p><script>alert("x")</script><img src=x onerror=y()>')
        )
    assert anon.get("/api/legal/terms").get_json()["content"] == "<p>a</p>"


def test_preview_replaces_the_effective_date_and_lists_the_placeholders(operator):
    url = f"{versions('terms')}/1/preview"
    fr = operator.post(url, json={"locale": "fr", "effectiveAt": "2027-03-01"}).get_json()
    assert "1er mars 2027" in fr["html"] and "[EFFECTIVE DATE]" not in fr["html"]
    assert "[LEGAL NAME]" in fr["placeholders"] and "[EFFECTIVE DATE]" not in fr["placeholders"]
    en = operator.post(url, json={"locale": "en", "effectiveAt": "2027-03-01"}).get_json()
    assert "March 1, 2027" in en["html"]
    assert operator.post(url, json={"locale": "de"}).get_json() == {"error": "invalid_choice", "field": "locale"}
    r = operator.post(url, json={"effectiveAt": "01/03/2027"})
    assert r.get_json() == {"error": "invalid_date", "field": "effectiveAt"}
    # the draft itself is not changed by a preview
    assert "[EFFECTIVE DATE]" in operator.get(f"{versions('terms')}/1").get_json()["contentFr"]


def test_a_later_version_waits_for_the_notice_and_mails_the_administrators(operator, monkeypatch, tmp_path):
    folder = tmp_path / "mail"
    monkeypatch.setenv("ERP_MAIL_FILE_DIR", str(folder))
    monkeypatch.setenv("ERP_PUBLIC_URL", "https://erp.example.test/")
    with database.session_scope() as s:
        s.execute(update(User).where(User.username == "admin").values(email="admin@example.test", lang="fr"))
    fill_draft(operator)
    assert publish(operator, effectiveAt="2000-01-01").get_json() == {"error": "invalid_date", "field": "effectiveAt"}
    assert publish(operator).status_code == 200
    assert not folder.exists() or not list(folder.glob("*.eml"))  # the first version: no notice
    assert operator.post(versions("terms"), json=CLEAN).status_code == 201
    soon = (datetime.now(UTC) + timedelta(days=5)).date().isoformat()
    r = publish(operator, version=2, effectiveAt=soon)
    assert r.status_code == 422 and r.get_json() == {
        "error": "notice_too_short",
        "field": "effectiveAt",
        "detail": "30",
    }
    r = publish(operator, version=2)  # by default: the notice delay
    assert r.status_code == 200, r.get_json()
    v = r.get_json()
    at = datetime.fromisoformat(v["effectiveAt"].replace("Z", "+00:00"))
    assert timedelta(days=29) < at - datetime.now(UTC) < timedelta(days=31)
    assert v["notified"] == 1
    mails = [message_from_bytes(p.read_bytes(), policy=email_policy) for p in sorted(folder.glob("*.eml"))]
    assert len(mails) == 1 and mails[0]["To"] == "admin@example.test"
    body = mails[0].get_body(("plain",)).get_content()
    assert "Conditions d'utilisation" in body and "https://erp.example.test/legal/terms?version=2" in body
    listed = {p["policy"]: p for p in operator.get(POLICIES).get_json()}["terms"]
    assert listed["current"]["version"] == 1 and listed["scheduled"] == {"version": 2, "effectiveAt": v["effectiveAt"]}


# ------------------------------------------------------------------ acceptances and the gate
def test_nothing_published_means_no_gate(login):
    user = login(["sales.invoices:view"])
    assert user.get("/api/summary").status_code == 200
    assert user.get("/api/legal/pending").get_json() == []


def test_the_gate_blocks_a_person_until_it_accepts(operator, login, client, anon):
    user = login(["sales.invoices:view"])  # created before the policies are published
    publish_both(operator)
    r = user.get("/api/summary")
    assert r.status_code == 403
    assert r.get_json() == {
        "error": "policy_acceptance_required",
        "detail": [{"policy": "privacy", "version": 1}, {"policy": "terms", "version": 1}],
    }
    assert user.get("/api/auth/me").status_code == 200  # sign-in, me and /api/legal/* answer
    assert user.get("/api/legal/terms").status_code == 200
    pending = user.get("/api/legal/pending").get_json()
    assert [(p["policy"], p["version"]) for p in pending] == [("privacy", 1), ("terms", 1)]
    assert all(p["effectiveAt"] for p in pending)
    assert client.get("/api/summary").status_code == 200  # the API key: no person, not gated
    assert anon.get("/api/legal/pending").status_code == 401
    assert client.get("/api/legal/pending").status_code == 401
    # wrong requests
    accept = "/api/legal/accept"
    assert user.post(accept, json={"policy": "cookies", "version": 1}).get_json() == {
        "error": "invalid_choice",
        "field": "policy",
    }
    assert user.post(accept, json={"policy": "terms", "version": 1, "locale": "de"}).get_json() == {
        "error": "invalid_choice",
        "field": "locale",
    }
    assert user.post(accept, json={"policy": "terms", "version": "x"}).get_json() == {
        "error": "invalid_value",
        "field": "version",
    }
    r = user.post(accept, json={"policy": "terms", "version": 2, "locale": "fr"})
    assert r.status_code == 409 and r.get_json() == {"error": "not_current", "detail": 1}
    # accept one, then the other
    assert user.post(accept, json={"policy": "terms", "version": 1, "locale": "en"}).status_code == 204
    assert user.post(accept, json={"policy": "terms", "version": 1, "locale": "fr"}).status_code == 204  # once kept
    r = user.get("/api/summary")
    assert r.status_code == 403 and r.get_json()["detail"] == [{"policy": "privacy", "version": 1}]
    assert user.post(accept, json={"policy": "privacy", "version": 1, "locale": "fr"}).status_code == 204
    assert user.get("/api/summary").status_code == 200
    assert user.get("/api/legal/pending").get_json() == []
    assert acceptances(user_id("u1")) == [("terms", 1, "app"), ("privacy", 1, "app")]


def test_a_new_version_gates_again_once_in_effect(operator, login):
    user = login(["sales.invoices:view"])
    publish_both(operator)
    for policy in ("terms", "privacy"):
        assert user.post("/api/legal/accept", json={"policy": policy, "version": 1}).status_code == 204
    assert operator.post(versions("terms"), json=CLEAN).status_code == 201
    assert publish(operator, version=2).status_code == 200  # in 30 days
    assert user.get("/api/summary").status_code == 200  # not in effect yet
    r = user.post("/api/legal/accept", json={"policy": "terms", "version": 2})
    assert r.status_code == 409 and r.get_json()["detail"] == 1
    with database.session_scope() as s:  # the notice delay has passed
        s.execute(
            update(PolicyVersion)
            .where(PolicyVersion.policy == "terms", PolicyVersion.version == 2)
            .values(effective_at=datetime.now(UTC) - timedelta(minutes=1))
        )
    r = user.get("/api/summary")
    assert r.status_code == 403 and r.get_json()["detail"] == [{"policy": "terms", "version": 2}]
    assert user.post("/api/legal/accept", json={"policy": "terms", "version": 2}).status_code == 204
    assert user.get("/api/summary").status_code == 200


def test_the_acceptances_are_kept_as_evidence(operator, login):
    user = login(["sales.invoices:view"])
    publish_both(operator)
    assert user.post("/api/legal/accept", json={"policy": "terms", "version": 1}).status_code == 204
    uid, account = user_id("u1"), account_of("u1")
    # the accepted text cannot be removed
    with pytest.raises(IntegrityError, match="fk_policy_acceptances_version"), database.session_scope() as s:
        s.execute(delete(PolicyVersion).where(PolicyVersion.policy == "terms", PolicyVersion.version == 1))
    # nor the user who accepted it
    with pytest.raises(IntegrityError, match="fk_policy_acceptances_user"), database.session_scope() as s:
        s.execute(delete(User).where(User.id == uid))
    # nor a row for a version that does not exist
    with pytest.raises(IntegrityError, match="fk_policy_acceptances_version"), database.session_scope() as s:
        s.execute(
            insert(PolicyAcceptance).values(
                user_id=uid, account_id=account, policy="terms", version=9, locale="fr", source="app"
            )
        )
    assert acceptances(uid) == [("terms", 1, "app")]


def test_missing_and_record_for_the_sign_up_and_the_invitation(app, operator, login):
    from powererp.container import container_of

    login(["sales.invoices:view"])
    legal = container_of(app).get("legal")
    with database.unit_of_work():
        assert legal.missing([]) == [] and legal.published() is False  # nothing published: nothing to accept
    publish_both(operator)
    uid, account = user_id("u1"), account_of("u1")
    with database.unit_of_work():
        assert legal.published() is True
        assert set(legal.current()) == {"terms", "privacy"}
        assert legal.missing([{"policy": "terms", "version": 1}, "x"]) == [{"policy": "privacy", "version": 1}]
        assert legal.missing([{"policy": "terms", "version": 1}, {"policy": "privacy", "version": "1"}]) == []
        sent = [
            {"policy": "terms", "version": 1},
            {"policy": "privacy", "version": 1},
            {"policy": "terms", "version": 5},
        ]
        assert legal.record(uid, account, sent, "en", "invite", "10.0.0.1", "UA") == 2  # version 5 does not exist
        assert legal.record(uid, account, sent, "en", "invite", "10.0.0.1", "UA") == 0  # once
        assert legal.pending(uid) == []
    assert acceptances(uid) == [("privacy", 1, "invite"), ("terms", 1, "invite")]


def test_the_gate_covers_the_users_and_roles_routes_of_a_gated_administrator(operator, login):
    """Only /api/auth/*, /api/health and /api/legal/* stay open: users, roles and permissions are gated too."""
    user = login(["sales.invoices:view"])
    uid = user.get("/api/auth/me").get_json()["id"]
    publish_both(operator)  # the administrator has accepted nothing yet
    with database.session_scope() as s:  # an account administrator again: the operator is never gated (below)
        s.execute(update(User).where(User.username == "admin").values(platform_role=""))
    gated = {"error": "policy_acceptance_required"}
    for method, path in [
        ("get", "/api/users"),
        ("get", f"/api/users/{uid}"),
        ("delete", f"/api/users/{uid}"),
        ("post", f"/api/users/{uid}/unlock"),
        ("get", "/api/roles"),
        ("get", "/api/roles/R1/history"),
        ("get", "/api/permissions"),
    ]:
        r = getattr(operator, method)(path)
        assert r.status_code == 403, (method, path, r.get_json())
        assert r.get_json()["error"] == gated["error"], (method, path)
    assert operator.get("/api/auth/me").status_code == 200
    assert operator.get("/api/health").status_code == 200
    for policy in ("terms", "privacy"):
        r = operator.post("/api/legal/accept", json={"policy": policy, "version": 1, "locale": "fr"})
        assert r.status_code == 204
    assert operator.get("/api/users").status_code == 200
    assert operator.get("/api/roles").status_code == 200
    assert operator.get(f"/api/users/{uid}").status_code == 200  # the user was not deleted while gated


def test_the_platform_operator_is_never_asked_to_accept_the_client_terms(operator):
    """The operator runs the service (Platform screens): the client terms are not theirs to accept (UI report A-11)."""
    publish_both(operator)  # the operator has accepted nothing
    assert operator.get("/api/legal/pending").get_json() == []
    assert operator.get(POLICIES).status_code == 200
    assert operator.get("/api/users").status_code == 200
