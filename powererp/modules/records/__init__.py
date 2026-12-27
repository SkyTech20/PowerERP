"""Generic records of any module (docs/decisions/0039 §2.1-2.2, 0041 §2.5): the chatter and the activities.

Services: "records" (RecordLog: messages, field tracking, the timeline) and "activities" (ActivityService). A module
plugs its table in with c.get("activities").register_model("<table>", RecordModel(...)); its own routes give the
chatter and the activities of one of its records (e.g. /api/v1/crm/leads/<no>/timeline).

GET  /api/v1/activities                ?user= (default: mine; * = all) &status= &due=overdue|today|planned
                                       &model= &resId= &from= &to= &page= &size=: paged, with my counts
                                       (only mine and those of the records I may see: record scope, decision 0045 C3)
GET  /api/v1/activities/reminders      my open activities whose reminder was sent (the in-app notifications)
GET / PUT / DELETE /api/v1/activities/<id>
POST /api/v1/activities/<id>/done      {cFeedback}: done (kept), the record's message, the next one of the chain
POST /api/v1/activities/<id>/cancel
CRUD /api/v1/activity-types            Call, Meeting, To-do... (crm.setup); lookup "activity_types"
The reminder job ("activities.reminders", every 5 minutes) sends each due reminder once (outbox "activity.reminder").
"""

from __future__ import annotations

from collections.abc import Callable

from flask import Blueprint, Flask, jsonify, request
from sqlalchemy import select

from powererp import database
from powererp.container import Container
from powererp.core import tenant
from powererp.core.http import json_payload, query_args
from powererp.core.idempotency import idempotent
from powererp.core.security import current_username
from powererp.core.values import text
from powererp.models import Company
from powererp.modules.auth import current_user
from powererp.modules.common.crud import register_crud_routes
from powererp.modules.common.registry import label_lookup
from powererp.store import store

from .repository import ActivityRepository, MessageRepository
from .service import (
    REMINDER_EVENT,
    ActivityService,
    ActivityTypeService,
    RecordLog,
    RecordModel,
    reminder_delivered,
)

__all__ = ["ActivityService", "RecordLog", "RecordModel", "register"]

REMIND_EVERY = 300  # seconds
DEFAULT_TYPES = [
    {"cCode": "TODO", "cDescFR": "À faire", "cDescEN": "To-do", "cCategory": "todo", "iDelayDays": 0},
    {"cCode": "CALL", "cDescFR": "Appel", "cDescEN": "Call", "cCategory": "call", "iDelayDays": 2},
    {"cCode": "MEETING", "cDescFR": "Rencontre", "cDescEN": "Meeting", "cCategory": "meeting", "iDelayDays": 7},
    {"cCode": "EMAIL", "cDescFR": "Courriel", "cDescEN": "E-mail", "cCategory": "email", "iDelayDays": 2},
    {"cCode": "DEADLINE", "cDescFR": "Échéance", "cDescEN": "Deadline", "cCategory": "deadline", "iDelayDays": 0},
]
for _t in DEFAULT_TYPES:
    _t.update({"cDelayFrom": "today", "cNextType": "", "cDefaultUser": "", "cIcon": "", "lActive": True})


def user_name(c: Container) -> Callable[[str], str]:
    """name (any case) -> the name of the active user of the tenant's account as the account writes it, else ""."""

    def find(name: str) -> str:
        if not text(name):
            return ""
        user = c.get("user_repository").by_username(database.current(), text(name), tenant.account_id())
        return str(user.username) if user is not None and user.active else ""

    return find


def user_exists(c: Container) -> Callable[[str], bool]:
    """name -> True when it is an active user of the tenant's account."""
    find = user_name(c)
    return lambda name: bool(find(name))


def caller_lang() -> str:
    """The language of the logged-in user, else (an API key, a job) of the company."""
    try:
        user = current_user()
    except RuntimeError:  # outside a request
        user = None
    if user is not None and user.get("lang"):
        return str(user["lang"])
    return str(database.current().scalar(select(Company.lang).where(Company.id == tenant.company_id())) or "fr")


def active_companies() -> list[int]:
    """The companies the platform jobs work on (every account's active ones)."""
    with database.session_scope() as s:
        return [int(i) for i in s.scalars(select(Company.id).where(Company.active.is_(True)).order_by(Company.id))]


def register(app: Flask, c: Container) -> None:
    records = c.register("records", RecordLog(MessageRepository(), current_username))
    types = c.register("activity_types", ActivityTypeService(store("activity_types"), {"lActive": True}))
    activities = c.register(
        "activities",
        ActivityService(
            ActivityRepository(),
            types,
            records,
            user_name(c),
            current_username,
            active_companies,
            lang=caller_lang,
        ),
    )

    bp = Blueprint("records", __name__)
    register_crud_routes(bp, "v1/activity-types", "activity_types", types, ("cCode", "cDescFR", "cDescEN"))

    @bp.route("/api/v1/activities")
    def activities_list():
        return jsonify(activities.search(query_args()))

    @bp.route("/api/v1/activities/reminders")
    def activities_reminders():
        return jsonify({"items": activities.reminders()})

    @bp.route("/api/v1/activities/<int:activity_id>", methods=["GET", "PUT", "DELETE"])
    def activity_item(activity_id):
        if request.method == "GET":
            return jsonify(activities.item(activity_id))
        if request.method == "DELETE":
            activities.delete(activity_id)
            return jsonify({"ok": True})
        return jsonify(activities.update(activity_id, json_payload()))

    @bp.route("/api/v1/activities/<int:activity_id>/done", methods=["POST"])
    @idempotent
    def activity_done(activity_id):
        body = request.get_json(silent=True) or {}
        return jsonify(activities.done(activity_id, text(body.get("cFeedback") if isinstance(body, dict) else "")))

    @bp.route("/api/v1/activities/<int:activity_id>/cancel", methods=["POST"])
    @idempotent
    def activity_cancel(activity_id):
        return jsonify(activities.cancel(activity_id))

    app.register_blueprint(bp)
    c.get("sales_dashboard").register("myDay", "crm.activities", activities.my_day)
    c.get("lookups").register("activity_types", label_lookup(types, ("cDescFR",), ("cDescEN", "cDescFR")))
    c.get("lifecycle").add(types.repo, "activity_types", DEFAULT_TYPES, clear_to=lambda: list(DEFAULT_TYPES))
    if "jobs" in c:  # not on the scratch app of the demo scenarios (factory.demo_snapshot)
        c.get("outbox_handlers").register(REMINDER_EVENT, reminder_delivered)
        c.get("jobs").add("activities.reminders", activities.send_reminders, every=REMIND_EVERY)
