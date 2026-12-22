"""The API foundations of decision 0042: X-Request-Id on every answer and in the audit log (with before / after), the
Idempotency-Key of the POST actions (the credit of a sales invoice is the example), the outbox and its dispatcher."""

import threading
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import func, select, update

from powererp import database
from powererp.container import container_of
from powererp.core import correlation, idempotency, outbox, tenant
from powererp.models import AuditEvent, IdempotencyKey, OutboxEvent

DAY = "2026-11-23"


def _posted_invoice(client):
    r = client.post(
        "/api/sales-invoices",
        json={"cCustomer": "HOTEL-LAURIER", "dDate": DAY, "lines": [{"cProduct": "TUBE-T8", "dQty": "4"}]},
    )
    no = r.get_json()["iNo"]
    r = client.post(f"/api/sales-invoices/{no}/post")
    assert r.status_code == 200, r.get_json()
    return no


def _credits_of(client, no):
    """The credit notes of the invoice iNo `no` (they name its posted number, cInvoiceNo)."""
    number = client.get(f"/api/sales-invoices/{no}").get_json()["cInvoiceNo"]
    items = client.get("/api/sales-invoices?size=500&f_cType=credit").get_json()["items"]
    return [i for i in items if number and str(i["cOrigInvoice"]) == str(number)]


def _company():
    with database.unit_of_work():
        return tenant.company_id()


def _key_row(key):
    with database.session_scope() as s:
        return s.execute(select(IdempotencyKey).where(IdempotencyKey.key == key)).scalar_one_or_none()


# ------------------------------------------------------------------ X-Request-Id


def test_every_answer_carries_a_request_id(client, anon):
    r = client.get("/api/health")
    made = r.headers["X-Request-Id"]
    assert len(made) == 32 and correlation.usable(made)
    assert client.get("/api/health").headers["X-Request-Id"] != made  # one per request
    assert client.get("/api/health", headers={"X-Request-Id": "skyai-run.7:42"}).headers["X-Request-Id"] == (
        "skyai-run.7:42"
    )
    bad = client.get("/api/health", headers={"X-Request-Id": "not ok\u00e9"}).headers["X-Request-Id"]
    assert bad != "not ok\u00e9" and len(bad) == 32  # a value that is not plain is replaced
    r = anon.get("/api/suppliers", headers={"X-Request-Id": "refused-1"})  # errors carry it too
    assert r.status_code == 401 and r.headers["X-Request-Id"] == "refused-1"
    assert client.get("/api/nothing-here", headers={"X-Request-Id": "nf-1"}).headers["X-Request-Id"] == "nf-1"


def test_the_audit_row_of_a_change_keeps_the_request_id(admin, login):
    cid = "audit-" + uuid.uuid4().hex[:8]
    r = admin.post(
        "/api/customers",
        json={"cCode": "CID-1", "cName": "Correlation", "cTaxGroup": "QC"},
        headers={"X-Request-Id": cid},
    )
    assert r.status_code == 201, r.get_json()
    other = login(["pur.po:view"])
    assert other.post("/api/customers", json={"cCode": "X"}, headers={"X-Request-Id": cid + "-no"}).status_code == 403
    with database.session_scope() as s:
        rows = {
            e.correlation_id: e for e in s.scalars(select(AuditEvent).where(AuditEvent.correlation_id.like(cid + "%")))
        }
    assert set(rows) == {cid, cid + "-no"}
    assert (rows[cid].event, rows[cid].before, rows[cid].after) == ("create", None, None)
    assert rows[cid + "-no"].event == "access_denied"


def test_the_audit_writer_keeps_before_and_after_masked(app):
    audit = container_of(app).get("audit")
    with correlation.use("job-audit-1"):
        audit.record(
            "change",
            "edit",
            "job",
            screen="sales.customers",
            before={"cName": "Old", "password": "s3cret"},
            after={"cName": "New", "dLimit": __import__("decimal").Decimal("12.50")},
        )
    audit.record("change", "edit", "job", correlation_id="given-1")
    with database.session_scope() as s:
        row = s.scalars(select(AuditEvent).where(AuditEvent.correlation_id == "job-audit-1")).one()
        assert (row.before, row.after) == ({"cName": "Old", "password": "***"}, {"cName": "New", "dLimit": "12.50"})
        given = s.scalars(select(AuditEvent).where(AuditEvent.correlation_id == "given-1")).one()
        assert (given.before, given.after) == (None, None)


# ------------------------------------------------------------------ Idempotency-Key


def test_a_retry_with_the_same_key_answers_the_same_credit_note(client):
    no = _posted_invoice(client)
    key = {"Idempotency-Key": str(uuid.uuid4())}
    first = client.post(f"/api/sales-invoices/{no}/credit", headers=key)
    assert first.status_code == 201 and "Idempotent-Replayed" not in first.headers
    again = client.post(f"/api/sales-invoices/{no}/credit", headers=key)
    assert (again.status_code, again.get_json()) == (201, first.get_json())
    assert again.headers["Idempotent-Replayed"] == "true"
    assert len(_credits_of(client, no)) == 1  # one draft, not two
    row = _key_row(key["Idempotency-Key"])
    assert (row.status, row.response_status, row.response["iNo"]) == ("done", 201, first.get_json()["iNo"])
    assert row.company_id == _company()
    # without the header the route works as before: a second draft
    assert client.post(f"/api/sales-invoices/{no}/credit").status_code == 201
    assert len(_credits_of(client, no)) == 2


def test_the_same_key_with_another_request_is_422(client):
    no = _posted_invoice(client)
    other = _posted_invoice(client)
    key = {"Idempotency-Key": "key-" + uuid.uuid4().hex}
    assert client.post(f"/api/sales-invoices/{no}/credit", headers=key).status_code == 201
    r = client.post(f"/api/sales-invoices/{other}/credit", headers=key)  # another path
    assert (r.status_code, r.get_json()) == (422, {"error": "idempotency_mismatch", "field": "Idempotency-Key"})
    r = client.post(f"/api/sales-invoices/{no}/credit?x=1", headers=key)  # another query
    assert r.status_code == 422
    assert _credits_of(client, other) == []


def test_a_key_still_running_is_409_and_a_stale_one_is_taken_over(client, clock):
    no = _posted_invoice(client)
    key = "busy-" + uuid.uuid4().hex
    with database.unit_of_work() as s:  # the first call is still running (claimed, no answer yet)
        s.add(
            IdempotencyKey(
                company_id=tenant.company_id(),
                key=key,
                request_hash="x" * 64,
                status="in_progress",
                created_at=clock.now(),
            )
        )
    r = client.post(f"/api/sales-invoices/{no}/credit", headers={"Idempotency-Key": key})
    assert r.status_code == 422  # another hash: never the same request
    with database.session_scope() as s:
        s.execute(update(IdempotencyKey).where(IdempotencyKey.key == key).values(request_hash=_hash_of(client, no)))
    r = client.post(f"/api/sales-invoices/{no}/credit", headers={"Idempotency-Key": key})
    assert (r.status_code, r.get_json()) == (409, {"error": "idempotency_in_progress", "field": "Idempotency-Key"})
    assert _credits_of(client, no) == []
    clock.advance(minutes=11)  # its request died: the claim is taken over
    assert client.post(f"/api/sales-invoices/{no}/credit", headers={"Idempotency-Key": key}).status_code == 201
    assert _key_row(key).status == "done"


def _hash_of(client, no):
    """The request_hash of POST /api/sales-invoices/<no>/credit without a body (what the decorator computes)."""
    app = client.application
    with app.test_request_context(f"/api/sales-invoices/{no}/credit", method="POST"):
        return idempotency.request_hash()


def test_an_error_answer_frees_the_key(client):
    no = _posted_invoice(client)
    draft = client.post(
        "/api/sales-invoices",
        json={"cCustomer": "HOTEL-LAURIER", "dDate": DAY, "lines": [{"cProduct": "TUBE-T8", "dQty": "1"}]},
    ).get_json()["iNo"]
    key = {"Idempotency-Key": "err-" + uuid.uuid4().hex}
    r = client.post(f"/api/sales-invoices/{draft}/credit", headers=key)
    assert (r.status_code, r.get_json()["error"]) == (409, "not_posted")
    assert _key_row(key["Idempotency-Key"]) is None  # not kept: the same key may be sent again
    r = client.post(f"/api/sales-invoices/{draft}/credit", headers=key)
    assert r.status_code == 409 and "Idempotent-Replayed" not in r.headers
    assert client.post(f"/api/sales-invoices/{no}/credit", headers=key).status_code == 201  # a new request now


def test_a_refused_commit_frees_the_key(client, monkeypatch):
    no = _posted_invoice(client)
    key = "commit-" + uuid.uuid4().hex
    from sqlalchemy.orm import Session

    real = Session.commit

    def refuse(self):
        raise RuntimeError("the database went away")

    monkeypatch.setattr(Session, "commit", lambda self: refuse(self) if _in_request() else real(self))
    r = client.post(f"/api/sales-invoices/{no}/credit", headers={"Idempotency-Key": key})
    monkeypatch.setattr(Session, "commit", real)
    assert r.status_code == 500
    assert _key_row(key) is None and _credits_of(client, no) == []
    assert client.post(f"/api/sales-invoices/{no}/credit", headers={"Idempotency-Key": key}).status_code == 201


def _in_request():
    from flask import g, has_request_context

    return has_request_context() and "_db_session" not in g and g.get("_erp_idempotency") is not None


@pytest.mark.parametrize("key", ["", "with space", "x" * 256, "caf\u00e9"])
def test_a_malformed_key_is_400(client, key):
    no = _posted_invoice(client)
    r = client.post(f"/api/sales-invoices/{no}/credit", headers={"Idempotency-Key": key})
    assert (r.status_code, r.get_json()) == (422, {"error": "invalid_value", "field": "Idempotency-Key"})
    assert _credits_of(client, no) == []


def test_two_calls_at_once_make_one_credit_note(client, app):
    no = _posted_invoice(client)
    key = {"Idempotency-Key": "race-" + uuid.uuid4().hex}
    answers, start = [], threading.Barrier(2)

    def call():
        c = app.test_client()
        c.environ_base["HTTP_X_API_KEY"] = client.environ_base["HTTP_X_API_KEY"]
        start.wait()
        r = c.post(f"/api/sales-invoices/{no}/credit", headers=key)
        answers.append((r.status_code, r.get_json()))

    threads = [threading.Thread(target=call) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    statuses = sorted(s for s, _ in answers)
    assert statuses in ([201, 201], [201, 409])  # replayed, or refused while the first one ran
    assert len(_credits_of(client, no)) == 1


def test_keys_expire_and_are_purged_after_48_hours(client, clock):
    no = _posted_invoice(client)
    key = {"Idempotency-Key": "old-" + uuid.uuid4().hex}
    assert client.post(f"/api/sales-invoices/{no}/credit", headers=key).status_code == 201
    clock.advance(hours=47)
    assert idempotency.purge() == 0
    clock.advance(hours=2)
    # expired but not purged yet: the key is new again
    r = client.post(f"/api/sales-invoices/{no}/credit", headers=key)
    assert r.status_code == 201 and "Idempotent-Replayed" not in r.headers
    assert len(_credits_of(client, no)) == 2
    clock.advance(hours=49)
    assert idempotency.purge() == 1 and _key_row(key["Idempotency-Key"]) is None


# ------------------------------------------------------------------ outbox


@pytest.fixture
def handlers(app):
    reg = container_of(app).get("outbox_handlers")
    added = []

    def add(event_type, fn):
        reg.register(event_type, fn)
        added.append(event_type)

    yield add
    for t in added:
        reg.unregister(t)


@pytest.fixture
def dispatcher(app):
    return container_of(app).get("outbox")


def _events(**where):
    with database.session_scope() as s:
        q = select(OutboxEvent).order_by(OutboxEvent.id)
        for k, v in where.items():
            q = q.where(getattr(OutboxEvent, k) == v)
        return list(s.scalars(q))


def test_an_event_is_saved_with_its_change_or_not_at_all():
    with database.unit_of_work(), correlation.use("req-1"):
        event_id = outbox.publish("test.ping", {"n": "1"})
    with pytest.raises(RuntimeError), database.unit_of_work():
        outbox.publish("test.ping", {"n": "2"})
        raise RuntimeError("the change fails")
    [e] = _events(type="test.ping")
    assert (e.id, e.payload, e.status, e.attempts, e.correlation_id) == (event_id, {"n": "1"}, "pending", 0, "req-1")
    assert e.company_id == _company()
    with pytest.raises(ValueError), database.unit_of_work():
        outbox.publish("", {})


def test_the_dispatcher_hands_each_event_to_its_handler_once(app, handlers, dispatcher):
    seen = []

    def ping(event):
        seen.append((event.type, event.payload, event.company_id, tenant.company_id(), correlation.current()))
        outbox.publish("test.pong", {"from": str(event.id)})  # the handler's writes are saved with it

    handlers("test.ping", ping)
    handlers("test.pong", lambda event: None)
    with database.unit_of_work(), correlation.use("req-ping"):
        first = outbox.publish("test.ping", {"n": "1"})
    assert dispatcher.run_once() == {"published": 2, "retried": 0, "failed": 0}
    company = _company()
    assert seen == [("test.ping", {"n": "1"}, company, company, "req-ping")]
    ping_row, pong_row = _events()
    assert (ping_row.status, pong_row.status, pong_row.payload) == ("published", "published", {"from": str(first)})
    assert pong_row.correlation_id == "req-ping" and ping_row.published_at is not None
    assert dispatcher.run_once() == {"published": 0, "retried": 0, "failed": 0}
    assert len(seen) == 1


def test_a_failing_handler_retries_with_backoff_then_fails(app, handlers, dispatcher, clock):
    calls = []

    def flaky(event):
        calls.append(event.attempts)
        outbox.publish("test.side_effect", {})  # rolled back with the failure
        raise ConnectionError("the other system is down")

    handlers("test.flaky", flaky)
    with database.unit_of_work():
        outbox.publish("test.flaky", {})
    assert dispatcher.run_once() == {"published": 0, "retried": 1, "failed": 0}
    [e] = _events()
    assert (e.status, e.attempts, e.last_error) == ("pending", 1, "ConnectionError: the other system is down")
    assert e.next_attempt_at == clock.now() + timedelta(seconds=30)
    assert dispatcher.run_once()["retried"] == 0  # not due yet
    for n in range(2, outbox.MAX_ATTEMPTS + 1):
        clock.advance(seconds=outbox.backoff(n - 1).total_seconds())
        assert sum(dispatcher.run_once().values()) == 1
    [e] = _events()
    assert (e.status, e.attempts) == ("failed", outbox.MAX_ATTEMPTS)
    assert calls == list(range(outbox.MAX_ATTEMPTS))
    clock.advance(days=1)
    assert dispatcher.run_once() == {"published": 0, "retried": 0, "failed": 0}  # failed: left alone

    # the failed list of the company, and a retry puts it back
    with database.unit_of_work():
        [listed] = dispatcher.failed()
        assert (listed["type"], listed["status"], listed["attempts"]) == ("test.flaky", "failed", outbox.MAX_ATTEMPTS)
        again = dispatcher.retry(listed["id"])
        assert (again["status"], again["attempts"]) == ("pending", 0)
        assert dispatcher.failed() == []
    handlers("test.side_effect", lambda event: None)
    container_of(app).get("outbox_handlers").unregister("test.flaky")
    container_of(app).get("outbox_handlers").register("test.flaky", lambda event: None)
    assert dispatcher.run_once() == {"published": 1, "retried": 0, "failed": 0}
    assert [e.type for e in _events()] == ["test.flaky"]  # the side effects of the failures never stayed


def test_an_event_without_a_handler_fails_like_any_error(dispatcher):
    with database.unit_of_work():
        outbox.publish("test.nobody", {})
    assert dispatcher.run_once()["retried"] == 1
    assert "no handler" in _events()[0].last_error


def test_two_dispatchers_never_take_the_same_event(app, handlers, dispatcher):
    seen, lock = [], threading.Lock()

    def slow(event):
        with lock:
            seen.append(event.id)

    handlers("test.many", slow)
    with database.unit_of_work():
        for n in range(20):
            outbox.publish("test.many", {"n": str(n)})
    threads = [threading.Thread(target=dispatcher.run_once) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(seen) == sorted({e.id for e in _events()}) and len(seen) == 20


def test_published_events_are_purged_after_a_week(handlers, dispatcher, clock):
    handlers("test.ping", lambda event: None)
    with database.unit_of_work():
        outbox.publish("test.ping", {})
        outbox.publish("test.nobody", {})
    dispatcher.run_once()
    clock.advance(days=6)
    assert dispatcher.purge() == 0
    clock.advance(days=2)
    assert dispatcher.purge() == 1
    assert [e.type for e in _events()] == ["test.nobody"]


def test_the_jobs_of_the_foundations_are_registered(app):
    jobs = container_of(app).get("jobs")
    assert {"outbox.dispatch", "outbox.purge", "idempotency.purge"} <= set(jobs.jobs)
    with database.session_scope() as s:
        assert s.scalar(select(func.count()).select_from(OutboxEvent)) == 0
    assert jobs.run("outbox.dispatch") == {"published": 0, "retried": 0, "failed": 0}
