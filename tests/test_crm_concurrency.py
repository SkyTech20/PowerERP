"""The CRM under real parallel requests (decision 0045 C1, C8; decisions 0003 and 0043 §2): two requests at the same
time on one lead, one activity, the last place of the contacts limit or the unassigned leads. One of them wins, the
other gets a documented answer, never a 500, and what is left in the database is consistent.

contend() makes the race certain without a sleep: another connection holds the row both requests need, they are
started, and the row is given back only once each of them waits for a lock (or has finished without needing it).
"""

from __future__ import annotations

import threading
import time

import pytest
from conftest import ADMIN_PASSWORD
from sqlalchemy import event, select, text
from test_crm_import import ready
from test_crm_scope import (
    ACTIVITIES,
    API,
    PIPE,
    PROSPECT,
    _act,
    _company,
    _contacts_limit,
    _contacts_used,
    _count,
    _customers,
    _item,
    _join,
    _lead,
    _lead_id,
    _me,
    _ok,
    _opp,
    crm,  # noqa: F401 (a fixture)
    no_propagation,  # noqa: F401 (a fixture)
)

from powererp import database
from powererp.container import container_of
from powererp.models.records import activities, record_messages

TIMEOUT = 30  # seconds: a race that takes longer is a dead lock of the test

# the rows that the requests of a race need
LEAD = "SELECT 1 FROM crm_leads WHERE id = :id FOR UPDATE"
ACTIVITY = "SELECT 1 FROM activities WHERE id = :id FOR UPDATE"
COMPANY = "SELECT 1 FROM companies WHERE id = :id FOR UPDATE"

WAITING = text("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'")


class Call:
    """A request running in its own thread: (status, body) once finished."""

    def __init__(self, fn):
        self.answer, self.error = None, None
        self.thread = threading.Thread(target=self._run, args=(fn,), daemon=True)
        self.thread.start()

    def _run(self, fn):
        try:
            r = fn()
            self.answer = (r.status_code, r.get_json())
        except Exception as e:  # raised in the test by result()
            self.error = e

    @property
    def running(self):
        return self.thread.is_alive()

    def result(self):
        self.thread.join(TIMEOUT)
        assert not self.running, "the request never ended"
        if self.error is not None:
            raise self.error
        return self.answer


def _until(condition, what):
    """Wait for a condition (polled: PostgreSQL does not tell who starts to wait for a lock)."""
    end, pause = time.monotonic() + TIMEOUT, threading.Event()
    while not condition():
        assert time.monotonic() < end, what
        pause.wait(0.01)


def _all_blocked(calls):
    """Every call that still runs waits for a lock."""
    with database.engine.connect() as con:
        return con.execute(WAITING).scalar_one() >= sum(c.running for c in calls)


def contend(lock, row_id, *requests):
    """The answers of these requests, which all met on the row held by `lock`."""
    with database.engine.connect() as holder:
        holder.execute(text(lock), {"id": row_id})
        calls = [Call(fn) for fn in requests]
        _until(lambda: _all_blocked(calls), "the requests never met")
        holder.rollback()
    return [c.result() for c in calls]


def _sessions(app, n=2):
    """n sessions of the administrator, one per thread."""
    out = []
    for _ in range(n):
        c = app.test_client()
        _ok(c.post("/api/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD}))
        out.append(c)
    return out


def _winner(answers, status=200):
    """(the index of the only answer with this status, the other answer)."""
    won = [i for i, a in enumerate(answers) if a[0] == status]
    assert len(won) == 1, answers
    return won[0], answers[1 - won[0]]


def _timeline(c, no):
    return _ok(c.get(f"{API}/leads/{no}/timeline"))["items"]


# ------------------------------------------------------------------ one lead
def test_win_against_lose_closes_the_lead_once(app, crm):  # noqa: F811
    a, b = _sessions(app)
    no = _opp(crm)["iNo"]
    answers = contend(
        LEAD,
        _lead_id(no),
        lambda: a.post(f"{API}/leads/{no}/win"),
        lambda: b.post(f"{API}/leads/{no}/lose", json={"cLostReason": "PRICE"}),
    )
    first, (status, body) = _winner(answers)
    assert (status, body["error"], body["field"]) == (409, "invalid_status", "cStatus")
    lead = _item(crm, no)
    expected = [("won", True, "WON", ""), ("lost", False, "NEW", "PRICE")][first]
    assert (lead["cStatus"], lead["lActive"], lead["cStage"], lead["cLostReason"]) == expected
    changes = [ch for m in _timeline(crm, no) for ch in m["changes"] if ch["cField"] == "cStatus"]
    assert [(c["cOld"], c["cNew"]) for c in changes] == [("open", expected[0])]


def test_two_saves_of_the_same_version_keep_the_first(app, crm):  # noqa: F811
    a, b = _sessions(app)
    lead = _lead(crm)
    no = lead["iNo"]
    answers = contend(
        LEAD,
        _lead_id(no),
        lambda: a.put(f"{API}/leads/{no}", json={"cName": "From A", "iVersion": 1}),
        lambda: b.put(f"{API}/leads/{no}", json={"cName": "From B"}, headers={"If-Match": '"1"'}),
    )
    first, (status, body) = _winner(answers)
    assert (status, body["error"], body["detail"]) == (409, "stale_version", "2")
    after = _item(crm, no)
    assert (after["cName"], after["iVersion"]) == (["From A", "From B"][first], 2)


def test_two_conversions_create_one_customer(app, crm):  # noqa: F811
    clients = _sessions(app)
    no, before = _lead(crm, **PROSPECT)["iNo"], _customers(crm)
    answers = contend(
        LEAD,
        _lead_id(no),
        *(lambda c=c: c.post(f"{API}/leads/{no}/convert", json={"action": "create"}) for c in clients),
    )
    first, (status, body) = _winner(answers)
    assert (status, body["error"]) == (409, "invalid_status")
    assert _customers(crm) == before + 1
    assert _item(crm, no)["cCustomer"] == answers[first][1]["cCustomer"] != ""


def test_one_idempotency_key_sent_twice_at_once_makes_one_lead(app, crm):  # noqa: F811
    """The second one is told that the first still runs (409), or gets its answer when that one has just ended."""
    clients = _sessions(app)
    barrier = threading.Barrier(2)

    def create(c):
        barrier.wait(TIMEOUT)
        return c.post(f"{API}/leads", json={"cName": "Once"}, headers={"Idempotency-Key": "at-once"})

    answers = [call.result() for call in [Call(lambda c=c: create(c)) for c in clients]]
    made = [body["iNo"] for status, body in answers if status == 201]
    refused = [body["error"] for status, body in answers if status != 201]
    assert len(set(made)) == 1 and refused in ([], ["idempotency_in_progress"]), answers
    assert _ok(crm.get(f"{API}/leads"))["total"] == 1


# ------------------------------------------------------------------ one activity
def test_two_done_finish_the_activity_once(app, crm):  # noqa: F811
    """One message on the lead and one next activity, whatever the number of clicks."""
    clients = _sessions(app)
    _ok(crm.put("/api/v1/activity-types/CALL", json={"cNextType": "EMAIL"}))
    no = _lead(crm)["iNo"]
    act = _act(crm, no, cType="CALL")["id"]
    answers = contend(ACTIVITY, act, *(lambda c=c: c.post(f"{ACTIVITIES}/{act}/done", json={}) for c in clients))
    _first, (status, body) = _winner(answers)
    assert (status, body["error"], body["detail"]) == (409, "invalid_status", "done")
    items = _timeline(crm, no)
    assert [i["cKind"] for i in items if i["type"] == "message"] == ["activity_done"]
    assert sorted((i["cType"], i["cStatus"]) for i in items if i["type"] == "activity") == [
        ("CALL", "done"),
        ("EMAIL", "open"),
    ]


def _no_orphans(c, no, lead_id, answers):
    """After a delete against another action: the lead is gone with all its rows, or all of it is there."""
    deleted, (status, body) = answers
    if deleted[0] == 200:
        assert c.get(f"{API}/leads/{no}").status_code == 404
        for table in (activities, record_messages):
            assert _count(table, res_model="crm_leads", res_id=lead_id) == 0, (table.name, answers)
        assert status in (200, 201) or (status, body["error"]) in ((404, "not_found"), (409, "conflict")), answers
    else:
        assert (deleted[0], deleted[1]["error"]) == (409, "conflict"), answers
        assert status in (200, 201), answers  # one of the two went through
        assert _item(c, no)["iNo"] == no


@pytest.mark.parametrize("met_on", ["lead", "activity"])
def test_a_delete_during_a_done_leaves_nothing_behind(app, crm, met_on):  # noqa: F811
    a, b = _sessions(app)
    no = _lead(crm)["iNo"]
    act, lead_id = _act(crm, no)["id"], _lead_id(no)
    answers = contend(
        *((LEAD, lead_id) if met_on == "lead" else (ACTIVITY, act)),
        lambda: a.delete(f"{API}/leads/{no}"),
        lambda: b.post(f"{ACTIVITIES}/{act}/done", json={"cFeedback": "Reached"}),
    )
    _no_orphans(crm, no, lead_id, answers)


@pytest.mark.parametrize("met_on", ["lead", "activity"])
@pytest.mark.parametrize("first", ["anonymize", "other"])
@pytest.mark.parametrize("what", ["done", "delete"])
def test_an_anonymization_against_a_done_or_a_delete_does_not_dead_lock(app, crm, what, first, met_on):  # noqa: F811
    """All of them lock the lead, then its activities: none is refused."""
    a, b = _sessions(app)
    no = _lead(crm, **PROSPECT)["iNo"]
    act, lead_id = [_act(crm, no)["id"] for _ in range(3)][0], _lead_id(no)

    def anonymize():
        return a.post(f"/api/privacy/lead/{no}/anonymize", json={})

    def other():
        return b.post(f"{ACTIVITIES}/{act}/done", json={}) if what == "done" else b.delete(f"{API}/leads/{no}")

    calls = [anonymize, other] if first == "anonymize" else [other, anonymize]
    answers = contend(*((LEAD, lead_id) if met_on == "lead" else (ACTIVITY, act)), *calls)
    anonymized, done = answers if first == "anonymize" else answers[::-1]
    assert done[0] == 200, answers
    assert anonymized[0] == 200 or (what == "delete" and anonymized[0] == 404), answers
    if what == "delete":
        _no_orphans(crm, no, lead_id, [done, (404, {"error": "not_found"})])


@pytest.mark.parametrize(
    "service, method, path, body",
    [("activities", "create", "activities", {"cSummary": "Late"}), ("records", "note", "messages", {"cBody": "Late"})],
)
def test_a_delete_during_a_new_activity_or_note_leaves_nothing_behind(
    app, crm, monkeypatch, service, method, path, body  # noqa: F811
):
    """The lead was found, then it is deleted before the row that names it is written."""
    a, b = _sessions(app)
    no = _lead(crm)["iNo"]
    lead_id = _lead_id(no)
    owner = container_of(app).get(service)
    write, found, go_on = getattr(owner, method), threading.Event(), threading.Event()

    def paused(*args, **kwargs):
        found.set()
        assert go_on.wait(TIMEOUT)
        return write(*args, **kwargs)

    monkeypatch.setattr(owner, method, paused)
    adding = Call(lambda: a.post(f"{API}/leads/{no}/{path}", json=body))
    assert found.wait(TIMEOUT)
    deleting = Call(lambda: b.delete(f"{API}/leads/{no}"))
    _until(lambda: not deleting.running or _all_blocked([deleting]), "the delete neither ended nor waited")
    go_on.set()
    added = adding.result()
    _no_orphans(crm, no, lead_id, [deleting.result(), added])


# ------------------------------------------------------------------ the last place of the contacts limit
def test_two_leads_for_the_last_place_make_one(app, crm, plan_tier):  # noqa: F811
    clients = _sessions(app)
    _contacts_limit(plan_tier, crm, free=1)
    used = _contacts_used(crm)
    answers = contend(
        COMPANY, _company(), *(lambda c=c: c.post(f"{API}/leads", json={"cName": "Last"}) for c in clients)
    )
    _first, (status, body) = _winner(answers, 201)
    assert (status, body["error"], body["field"]) == (409, "limit_reached", "contacts")
    assert _contacts_used(crm) == used + 1
    assert _ok(crm.get(f"{API}/leads"))["total"] == 1


@pytest.mark.parametrize("free, lead_status", [(1, 201), (0, 409)])
def test_a_conversion_against_a_new_lead_stays_within_the_limit(app, crm, plan_tier, free, lead_status):  # noqa: F811
    """The conversion takes no place (0045 C8), so it always passes; the new lead has the last one, if there is one."""
    a, b = _sessions(app)
    no = _lead(crm, **PROSPECT)["iNo"]
    _contacts_limit(plan_tier, crm, free=free)
    used = _contacts_used(crm)
    converted, created = contend(
        COMPANY,
        _company(),
        lambda: a.post(f"{API}/leads/{no}/convert", json={"action": "create"}),
        lambda: b.post(f"{API}/leads", json={"cName": "Last"}),
    )
    assert converted[0] == 200 and converted[1]["cCustomer"], converted
    assert created[0] == lead_status, created
    if lead_status == 409:
        assert (created[1]["error"], created[1]["field"]) == ("limit_reached", "contacts")
    assert _contacts_used(crm) == used + free  # the limit exactly


@pytest.mark.parametrize("first", ["creation", "import"])
@pytest.mark.parametrize("what", ["customer", "conversion"])
def test_a_new_customer_during_an_import_does_not_dead_lock(  # noqa: F811
    app, crm, plan_tier, monkeypatch, what, first  # noqa: F811
):
    """Both take the lock of the contacts limit, then the code sequence. The first one stops between the two (after
    its limit's lock and, for a creation, its code); the other starts, waits, and both go through."""
    a, b = _sessions(app)
    no = _lead(crm, **PROSPECT)["iNo"]
    job = ready(crm, b"Name;City\nZqa Imported One;Laval\n")
    _contacts_limit(plan_tier, crm, free=5)
    before = _customers(crm)
    owner, step = {"creation": ("customers", "_take_code"), "import": ("crm_imports", "_check_limit")}[first]
    owner = container_of(app).get(owner)
    real, there, go_on = getattr(owner, step), threading.Event(), threading.Event()

    def paused(*args):
        out = real(*args)
        there.set()
        assert go_on.wait(TIMEOUT)
        return out

    monkeypatch.setattr(owner, step, paused)

    def create():
        if what == "customer":
            return a.post("/api/customers", json={"cName": "Zq Manual"})
        return a.post(f"{API}/leads/{no}/convert", json={"action": "create"})

    def confirm():
        return b.post(f"/api/v1/imports/{job['id']}/confirm")

    calls = [Call(create if first == "creation" else confirm)]
    assert there.wait(TIMEOUT)
    calls.append(Call(confirm if first == "creation" else create))
    _until(lambda: not calls[1].running or _all_blocked(calls[1:]), "the second one neither ended nor waited")
    go_on.set()
    answers = [call.result() for call in calls]
    assert all(status in (200, 201) for status, _body in answers), answers
    assert _customers(crm) == before + 2


@pytest.mark.parametrize("what", ["conversion", "customer cleared", "contact"])
def test_an_import_and_a_change_of_a_record_it_updates_do_not_dead_lock(app, crm, plan_tier, what):  # noqa: F811
    """The change locks its lead / customer, then the company (the contacts limit): the import too. The company is held
    until both wait, the import first in the queue."""
    a, b = _sessions(app)
    if what == "contact":
        row = _ok(
            crm.post("/api/customers", json={"cCode": "ZQLOCK", "cName": "Zq", "contacts": [{"cName": "One"}]}), 201
        )
        job = ready(crm, b"Customer;Name\nZQLOCK;Two\n", kind="contacts")
        body = {**row, "contacts": [*row["contacts"], {"cName": "Three"}]}
        change = lambda: b.put("/api/customers/ZQLOCK", json=body)  # noqa: E731
    else:
        linked = {"cCustomer": "HOTEL-LAURIER"} if what == "customer cleared" else {}
        no = _lead(crm, **{**PROSPECT, "cExternalId": "ZQ-1", **linked})["iNo"]
        job = ready(crm, b"External ID;Title;City\nZQ-1;Known;Laval\nZQ-2;New one;Laval\n", kind="leads")
        change = {
            "conversion": lambda: b.post(f"{API}/leads/{no}/convert", json={"action": "create"}),
            "customer cleared": lambda: b.put(f"{API}/leads/{no}", json={"cCustomer": ""}),
        }[what]
    _contacts_limit(plan_tier, crm, free=5)
    calls = []
    with database.engine.connect() as holder:
        # NO KEY: the mode of the limit's own lock, the foreign keys to the company go through
        holder.execute(text("SELECT 1 FROM companies WHERE id = :id FOR NO KEY UPDATE"), {"id": _company()})
        for fn in (lambda: a.post(f"/api/v1/imports/{job['id']}/confirm"), change):
            calls.append(Call(fn))
            _until(lambda: _all_blocked(calls), "the requests never met")
        holder.rollback()
    done, changed = (call.result() for call in calls)
    assert done[0] == 200 and done[1]["counts"]["error"] == 0, done
    if what == "contact":  # the import wrote the customer first: this form is out of date, and says so
        assert (changed[0], changed[1]["error"]) == (409, "stale_version"), changed
        names = [c["cName"] for c in _ok(crm.get("/api/customers/ZQLOCK"))["contacts"]]
        assert names == ["One", "Two"]
    else:
        assert changed[0] == 200, changed
        lead = _item(crm, no)
        assert (lead["cCity"], bool(lead["cCustomer"])) == ("Laval", what == "conversion")
        assert done[1]["counts"]["update"] == 1


def _web_form(app, c):
    """post(n): the answer to a visitor of the public form of the administrator's company."""
    token = _ok(c.put(f"{API}/settings/web-form", json={"lEnabled": True}))["cToken"]

    def post(n):
        data = {"token": token, "idempotencyKey": f"visit-{n}", "cEmail": f"v{n}@example.com"}
        return app.test_client().post("/api/v1/public/crm/web-leads", data=data)

    return post


def test_two_web_posts_at_once_make_two_leads(app, crm, plan_tier):  # noqa: F811
    """With room for both, no visitor is lost (they lock the company's row in the same order: no dead lock)."""
    post = _web_form(app, crm)
    _contacts_limit(plan_tier, crm, free=10)
    answers = contend(COMPANY, _company(), lambda: post(1), lambda: post(2))
    assert [(status, body.get("ok")) for status, body in answers] == [(201, True), (201, True)], answers
    assert _ok(crm.get(f"{API}/leads?q=example.com"))["total"] == 2


def test_two_web_posts_for_the_last_place_make_one_lead(app, crm, plan_tier):  # noqa: F811
    """The second visitor gets the neutral answer (200, ok false: 0043 §1), not an error."""
    post = _web_form(app, crm)
    _contacts_limit(plan_tier, crm, free=1)
    used = _contacts_used(crm)
    answers = contend(COMPANY, _company(), lambda: post(1), lambda: post(2))
    _first, (status, body) = _winner(answers, 201)
    assert (status, body.get("ok")) == (200, False), answers
    assert _contacts_used(crm) == used + 1
    assert _ok(crm.get(f"{API}/leads?q=example.com"))["total"] == 1
    assert _ok(crm.get(f"{API}/settings/web-form"))["refused"]["count"] == 1


def test_a_web_post_passes_on_a_connection_that_uses_generic_plans(app, crm, no_propagation):  # noqa: F811
    """A connection that ran a statement about ten times plans it without its values (psycopg prepares it, then
    PostgreSQL makes a generic plan). An ON CONFLICT on a partial index whose condition is a parameter then fails."""
    post = _web_form(app, crm)

    def generic(dbapi_connection, _record, _proxy):
        dbapi_connection.prepare_threshold = 0
        with dbapi_connection.cursor() as cur:
            cur.execute("SET plan_cache_mode = force_generic_plan")

    event.listen(database.engine, "checkout", generic)
    try:
        r = post(1)
    finally:
        event.remove(database.engine, "checkout", generic)
        database.engine.dispose()  # the settings go with their connections
    assert _ok(r, 201)["ok"] is True


# ------------------------------------------------------------------ "Assign now"
@pytest.mark.parametrize("scoped", [False, True], ids=["administrator", "own-scope"])
def test_two_assign_now_give_each_lead_once(app, crm, login, scoped):  # noqa: F811
    """Whoever asks (a role of scope own too: the assignment is a system path, 0045 C2), each lead is given, told and
    notified once, in turn."""
    members = [_me(login(PIPE)) for _ in range(2)]
    clients = [login(["crm.setup:view", "crm.setup:edit"]) for _ in range(2)] if scoped else _sessions(app)
    nos = [_lead(crm, cTeam="DIRECT")["iNo"] for _ in range(4)]
    _join(crm, "DIRECT", *members, lAssignEnabled=True)
    _ok(crm.put(f"{API}/settings/assignment", json={"lEnabled": True, "cDefaultTeam": "DIRECT"}))
    answers = contend(LEAD, _lead_id(nos[0]), *(lambda c=c: c.post(f"{API}/assign", json={}) for c in clients))
    assert [status for status, _body in answers] == [200, 200], answers
    assert sum(body["assigned"] for _status, body in answers) == len(nos)
    assert all(body["left"] == 0 for _status, body in answers)
    owners = [_item(crm, no)["cSalesperson"] for no in nos]
    assert sorted(owners) == sorted(members * 2)
    for no, owner in zip(nos, owners, strict=True):
        with database.engine.connect() as con:
            q = select(activities.c.assigned_user).where(activities.c.res_id == _lead_id(no))
            assert con.execute(q).scalars().all() == [owner]
        assert _count(record_messages, res_model="crm_leads", res_id=_lead_id(no), kind="system") == 1
