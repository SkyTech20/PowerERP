"""The generic records of any module (docs/decisions/0039 §2.1-2.2, 0041 §2.5): the chatter and the activities.

RecordLog (container "records"): the messages of a record (res_model = its table, res_id = the id of its row)
    log(model, res_id, kind, body_html="", subject="", author=None)   a message (note, system, activity_done...)
    note(model, res_id, body, subject="")                             a note typed by a user (plain text, escaped)
    track(model, res_id, before, after, fields)                       one "tracking" message with the fields changed
    timeline(model, res_id, before=None, limit=50)                    the messages and activities, newest first
    forget(model, res_ids)                                            the record is deleted: its messages go too

ActivityService (container "activities"): the follow-ups of a record, with a due date, a reminder and their
completion. A module plugs its table in with register_model(model, RecordModel(...)) (the branch of the record,
what to do when an activity is done, the label of the record in "my activities"). Overdue / today / planned are
computed against the business day (powererp.core.clock.today()), never stored. The reminder job
(send_reminders, every 5 minutes) marks each due reminder sent once and publishes the outbox event
"activity.reminder" (the e-mail to the assignee is the mail task's handler; the in-app list is reminders()).
Record scope (decision 0045 C3): a caller sees the activities assigned to it and those of the records it may see
(RecordModel.visible, a condition of the record's module applied in SQL, so totals and pages are exact); another one is
404. The internal paths (done's next activity, the module's own create / of_record, the reminder job) are not scoped.
"""

from __future__ import annotations

import html
import logging
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

from powererp import database
from powererp import schemas as S
from powererp.core import capabilities, clock, outbox, tenant
from powererp.core.errors import AppError, NotFound
from powererp.core.values import MAX_ID, business_tz, int_in, text
from powererp.modules.common.crud import CrudService
from powererp.modules.common.forms import RecordForm, Row
from powererp.store import Store

from .repository import Access, ActivityRepository, MessageRepository

logger = logging.getLogger(__name__)

REMINDER_EVENT = "activity.reminder"
REMINDER_FEATURE = "crm.basic"  # the reminders pause when the plan no longer opens the CRM (0041 §12.1)
MAX_PAGE = 200
MY_DAY_ITEMS = 6  # the activities shown on the dashboard


# ---------------------------------------------------------------- time helpers
def ts_out(value: datetime | None) -> str:
    """A timestamp of the API: the business time zone, to the second, with its offset; "" when empty."""
    if value is None:
        return ""
    return value.astimezone(business_tz()).isoformat(timespec="seconds")


def ts_in(value: Any, field: str) -> datetime | None:
    """An ISO date-time sent by a client (no offset: the business time zone); None when empty; 422 invalid_value."""
    v = text(value)
    if not v:
        return None
    try:
        at = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        raise AppError("invalid_value", field) from None
    if not 1 < at.year < 9999:  # the first and last years have no equivalent in another time zone
        raise AppError("invalid_value", field)
    return at.replace(tzinfo=business_tz()) if at.tzinfo is None else at


def day_in(value: Any, field: str) -> date | None:
    v = text(value)[:10]
    if not v:
        return None
    try:
        return date.fromisoformat(v)
    except ValueError:
        raise AppError("invalid_date", field) from None


def period_in(args: Mapping[str, str]) -> tuple[date | None, date | None, datetime | None, datetime | None]:
    """The period of a report, ?from= to ?to= (business days, both included): (from, to, start, end), its instants
    in [start, end); None = open. 422 invalid_date/<field>."""
    tz = business_tz()
    first, last = day_in(args.get("from"), "from"), day_in(args.get("to"), "to")
    if last == date.max:  # it has no next day
        raise AppError("invalid_date", "to")
    start = datetime.combine(first, time.min, tz) if first else None
    end = datetime.combine(last + timedelta(days=1), time.min, tz) if last else None
    return first, last, start, end


def limit_in(args: Mapping[str, str]) -> int:
    """?limit= of a timeline: 50 by default, kept between 1 and MAX_PAGE."""
    return max(1, min(int_in(args.get("limit") or 50, "limit"), MAX_PAGE))


def page_in(args: Mapping[str, str], default: int = 50) -> tuple[int, int]:
    """(page, size) of ?page=&size=: the page from 1, the size kept between 1 and MAX_PAGE."""
    page = max(1, int_in(args.get("page") or 1, "page"))
    return page, max(1, min(int_in(args.get("size") or default, "size"), MAX_PAGE))


def body_html(plain: str) -> str:
    """A text typed by a user, as the HTML a message keeps: escaped, its line breaks kept."""
    return html.escape(plain).replace("\r\n", "\n").replace("\n", "<br>")


# ---------------------------------------------------------------- the chatter
class RecordLog:
    def __init__(self, repo: MessageRepository, username: Callable[[], str]) -> None:
        self.repo = repo
        self.username = username

    def log(
        self,
        model: str,
        res_id: int,
        kind: str,
        body_html: str = "",
        subject: str = "",
        author: str | None = None,
        changes: Iterable[Row] = (),
    ) -> int:
        return self.repo.add(
            {
                "res_model": model,
                "res_id": res_id,
                "kind": kind,
                "subject": subject,
                "body_html": body_html,
                "author_user": self.username() if author is None else author,
                "created_at": clock.utcnow(),
            },
            changes,
        )

    def note(self, model: str, res_id: int, body: str, subject: str = "") -> Row:
        """A note typed by a user: 422 required/cBody when empty."""
        if not text(body):
            raise AppError("required", "cBody")
        now = clock.utcnow()
        values = {
            "kind": "note",
            "subject": text(subject),
            "body_html": body_html(text(body)),
            "author_user": self.username(),
            "author_name": "",
            "author_email": "",
            "created_at": now,
        }
        mid = self.repo.add({"res_model": model, "res_id": res_id, **values})
        return self.message_view({"id": mid, **values})

    def track(
        self, model: str, res_id: int, before: Mapping[str, Any], after: Mapping[str, Any], fields: Mapping[str, str]
    ) -> int | None:
        """One "tracking" message with a row per field of `fields` (API name -> i18n label key) whose value changed;
        None when none did."""
        changes = [
            {"field": f, "label_key": key, "old_value": _shown(before.get(f)), "new_value": _shown(after.get(f))}
            for f, key in fields.items()
            if _shown(before.get(f)) != _shown(after.get(f))
        ]
        if not changes:
            return None
        return self.log(model, res_id, "tracking", changes=changes)

    def forget(self, model: str, res_ids: Iterable[int]) -> None:
        self.repo.forget(model, list(res_ids))

    def timeline(
        self,
        model: str,
        res_id: int,
        activities: ActivityService | None = None,
        before: str = "",
        limit: int = 50,
    ) -> dict[str, Any]:
        """The read model of a record's history: its messages (notes, field changes, activities done...) and its
        activities (open, done, cancelled), newest first: {"items": [{"type": "message" | "activity", ...}], "next"}.
        Keyset paging: `before` = the `next` of the previous page (opaque), "" for the first page."""
        cursor = _cursor_in(before)

        def after_cursor(rank: int) -> tuple[datetime, int] | None:
            if cursor is None:
                return None
            at, c_rank, c_id = cursor
            if rank < c_rank:
                return at, 2**62  # same instant: every row of this source comes after the cursor
            return at, (c_id if rank == c_rank else 0)

        items: list[tuple[datetime, int, int, Row]] = [
            (m["created_at"], _RANKS["message"], m["id"], {"type": "message", **self.message_view(m)})
            for m in self.repo.of_record(model, res_id, after_cursor(_RANKS["message"]), limit + 1)
        ]
        if activities is not None:
            rows = activities.repo.of_record(model, res_id, after_cursor(_RANKS["activity"]), limit + 1)
            items += [
                (a["created_at"], _RANKS["activity"], a["id"], {"type": "activity", **v})
                for a, v in zip(rows, activities.views(rows), strict=True)
            ]
        items.sort(key=lambda it: (it[0], it[1], it[2]), reverse=True)
        page = items[:limit]
        nxt = ""
        if len(items) > limit:
            at, rank, rid, _row = page[-1]
            nxt = f"{at.isoformat()}|{rank}|{rid}"
        return {"items": [it[3] for it in page], "next": nxt}

    @staticmethod
    def message_view(m: Mapping[str, Any]) -> Row:
        return {
            "id": m["id"],
            "cKind": m["kind"],
            "cSubject": m["subject"],
            "cBody": m["body_html"],
            "cAuthor": m["author_user"] or m["author_name"] or m["author_email"],
            "dCreated": ts_out(m["created_at"]),
            "changes": [
                {"cField": c["field"], "cLabelKey": c["label_key"], "cOld": c["old_value"], "cNew": c["new_value"]}
                for c in m.get("changes", [])
            ],
        }


_RANKS = {"message": 0, "activity": 1}  # at the same instant, an activity comes before a message (newest first)


def _cursor_in(value: str) -> tuple[datetime, int, int] | None:
    """The `next` of a timeline page: "<ISO instant>|<rank>|<id>"; 422 invalid_value/before when malformed."""
    v = text(value)
    if not v:
        return None
    try:
        at, rank, rid = v.split("|")
        instant = datetime.fromisoformat(at)
        if instant.tzinfo is None or not 1 < instant.year < 9999:
            raise ValueError(at)
        return instant, int_in(rank, "before"), int_in(rid, "before", MAX_ID)
    except ValueError:
        raise AppError("invalid_value", "before") from None


def _shown(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


# ---------------------------------------------------------------- activities
@dataclass(frozen=True)
class RecordModel:
    """How the activities reach a module's records (ActivityService.register_model)."""

    # the branch of the record (its row id), copied on its activities; None: the whole company's
    branch_of: Callable[[int], int | None]
    # locks the record's row, False when it is gone: done() takes it before the activity, as the delete of the record
    # does (one lock order: the record, then its activities); None: nothing to lock
    lock: Callable[[int], bool] | None = None
    # what the module does when one of its activities is done (e.g. the lead's dLastActivity); None: nothing
    on_done: Callable[[int], None] | None = None
    # {res_id: {...}}: how the records are shown in a list of activities (e.g. {"iNo": 12, "cName": "..."})
    labels: Callable[[list[int]], dict[int, Row]] | None = None
    # the records the caller may see: a condition on the column holding their row id; None (or no hook): all of them
    visible: Callable[[], Callable[[Any], Any] | None] | None = None


ACTIVITY_INPUT = {
    "cType": "s",
    "cSummary": "s",
    "cNote": "s",
    "cAssignedUser": "s",
    "dDeadline": "date",
    "dRemindAt": "s",  # ISO date-time (the business time zone when it has no offset); empty = no reminder
}


class ActivityTypeService(CrudService):
    """Activity types (Call, Meeting, To-do...): crm.setup."""

    def __init__(self, repo: Store, defaults: Row | None = None) -> None:
        super().__init__(repo, S.ACTIVITY_TYPE, defaults)

    def validate(self, row: Row, is_new: bool) -> None:
        if row["iDelayDays"] < 0:
            raise AppError("negative", "iDelayDays")
        nxt = text(row.get("cNextType"))
        if nxt:
            found = self.find(nxt)
            if found is None:
                raise AppError("unknown_ref", "cNextType")
            row["cNextType"] = found["cCode"]


class ActivityService:
    def __init__(
        self,
        repo: ActivityRepository,
        types: ActivityTypeService,
        records: RecordLog,
        user_name: Callable[[str], str],
        username: Callable[[], str],
        companies: Callable[[], list[int]] | None = None,
        publish: Callable[..., Any] = outbox.publish,
        lang: Callable[[], str] = lambda: "fr",
    ) -> None:
        """user_name(name): the name of the active user as its account writes it, "" when unknown; lang(): the
        caller's language (the default summaries); companies(): the active companies (the reminder job); publish(type, payload): the outbox.
        """
        self.repo = repo
        self.publish = publish
        self.types = types
        self.records = records
        self.user_name = user_name
        self.lang = lang
        self.username = username
        self.companies = companies or (lambda: [])
        self.models: dict[str, RecordModel] = {}
        self.form = RecordForm(ACTIVITY_INPUT)

    def register_model(self, model: str, hooks: RecordModel) -> None:
        self.models[model] = hooks

    # ------------------------------------------------------------ views
    @staticmethod
    def state(row: Mapping[str, Any], today: date) -> str:
        """overdue / today / planned (open), else its status (done, cancelled)."""
        if row["status"] != "open":
            return str(row["status"])
        if row["deadline"] < today:
            return "overdue"
        return "today" if row["deadline"] == today else "planned"

    def view(self, row: Mapping[str, Any], today: date | None = None, label: Row | None = None) -> Row:
        out = {
            "id": row["id"],
            "cResModel": row["res_model"],
            "iResId": row["res_id"],
            "cType": row["type_code"],
            "cSummary": row["summary"],
            "cNote": row["note_html"],
            "cAssignedUser": row["assigned_user"],
            "dDeadline": row["deadline"].isoformat(),
            "dRemindAt": ts_out(row["remind_at"]),
            "dReminded": ts_out(row["reminded_at"]),
            "cStatus": row["status"],
            "cState": self.state(row, today or clock.today()),
            "dDone": ts_out(row["done_at"]),
            "cDoneBy": row["done_by"],
            "cFeedback": row["feedback"],
            "cCreatedBy": row["created_by"],
            "dCreated": ts_out(row["created_at"]),
            "branchId": row["branch_id"],
        }
        if label is not None:
            out["record"] = label
        return out

    def _labels(self, rows: list[Row]) -> dict[tuple[str, int], Row]:
        out: dict[tuple[str, int], Row] = {}
        by_model: dict[str, list[int]] = {}
        for r in rows:
            by_model.setdefault(r["res_model"], []).append(r["res_id"])
        for model, ids in by_model.items():
            hooks = self.models.get(model)
            if hooks is not None and hooks.labels is not None:
                for rid, label in hooks.labels(sorted(set(ids))).items():
                    out[(model, rid)] = label
        return out

    def views(self, rows: list[Row]) -> list[Row]:
        today = clock.today()
        labels = self._labels(rows)
        return [self.view(r, today, labels.get((r["res_model"], r["res_id"]))) for r in rows]

    # ------------------------------------------------------------ reads
    def _access(self) -> Access | None:
        """What the caller may see, None when it sees the records of every model (the scope `all`)."""
        visible = {m: hooks.visible() if hooks.visible is not None else None for m, hooks in self.models.items()}
        return None if all(v is None for v in visible.values()) else (self.username(), visible)

    def get(self, activity_id: int, lock: bool = False) -> Row:
        """The activity, 404 when unknown or when the caller may see neither it nor its record."""
        row = self.repo.get(activity_id, lock=lock, access=self._access())
        if row is None or row["res_model"] not in self.models:
            raise NotFound()
        return row

    def item(self, activity_id: int) -> Row:
        return self.views([self.get(activity_id)])[0]

    def search(self, args: Mapping[str, str]) -> dict[str, Any]:
        """The activities of a user (?user=, default the caller's own; * = everyone's), by status (?status=open by
        default; done, cancelled, all), due (?due=overdue|today|planned), record (?model=&resId=), due dates
        (?from=&to=), paged (?page=&size=, at most 200): {"total", "page", "size", "items", "counts"} where counts
        are the caller's own open activities overdue / today / planned, whatever the filter."""
        who = text(args.get("user"))
        user = None if who == "*" else (who or self.username())
        status = text(args.get("status")) or "open"
        statuses = {"open": ("open",), "done": ("done",), "cancelled": ("cancelled",), "all": ()}.get(status)
        if statuses is None:
            raise AppError("invalid_choice", "status")
        due = text(args.get("due"))
        if due and due not in ("overdue", "today", "planned"):
            raise AppError("invalid_choice", "due")
        model = text(args.get("model"))
        res_id = text(args.get("resId"))
        page, size = page_in(args)
        today = clock.today()
        total, rows = self.repo.search(
            user=user,
            statuses=statuses,
            due=due,
            today=today,
            res_model=model,
            res_ids=[int_in(res_id, "resId", MAX_ID)] if res_id else None,
            day_from=day_in(args.get("from"), "from"),
            day_to=day_in(args.get("to"), "to"),
            page=page,
            size=size,
            models=tuple(self.models),
            access=self._access(),
        )
        return {"total": total, "page": page, "size": size, "items": self.views(rows), "counts": self.counts()}

    def counts(self) -> dict[str, int]:
        """The caller's own open activities (always visible to it)."""
        today, models = clock.today(), tuple(self.models)
        return {
            due: self.repo.search(user=self.username(), due=due, today=today, page=1, size=1, models=models)[0]
            for due in ("overdue", "today", "planned")
        }

    def reminders(self) -> list[Row]:
        """The caller's open activities whose reminder was sent (the in-app notifications), due first."""
        _total, rows = self.repo.search(
            user=self.username(), page=1, size=MAX_PAGE, models=tuple(self.models), reminded=True
        )
        return self.views(rows)

    def of_record(self, model: str, res_id: int) -> list[Row]:
        return self.views(self.repo.of_record(model, res_id, limit=MAX_PAGE))

    def next_open(self, model: str, res_ids: Sequence[int]) -> dict[int, Row]:
        """The earliest open activity of each record, whoever it is assigned to (0046 D3): {record id: {id, cType,
        cSummary, dDeadline, cState}}."""
        today = clock.today()
        return {
            rid: {
                "id": r["id"],
                "cType": r["type_code"],
                "cSummary": r["summary"],
                "dDeadline": r["deadline"].isoformat(),
                "cState": self.state(r, today),
            }
            for rid, r in self.repo.next_open(model, res_ids).items()
        }

    def my_day(self) -> dict[str, Any]:
        """The dashboard's "My day" (0046 D3): the caller's own open activities, how many are overdue and due today,
        and the first ones, oldest due date first."""
        today, items, counts = clock.today(), [], {}
        for due in ("overdue", "today"):
            counts[due], rows = self.repo.search(
                user=self.username(), due=due, today=today, page=1, size=MY_DAY_ITEMS, models=tuple(self.models)
            )
            items += rows
        return {**counts, "items": self.views(items[:MY_DAY_ITEMS])}

    # ------------------------------------------------------------ writes
    def _type(self, code: str) -> Row | None:
        if not code:
            return None
        found = self.types.find(code)
        if found is None or not found.get("lActive"):
            raise AppError("unknown_ref", "cType")
        return found

    def _user(self, name: str, field: str = "cAssignedUser") -> str:
        found = self.user_name(name)
        if not found:
            raise AppError("unknown_ref", field)
        return found

    def _default_summary(self, kind: Row) -> str:
        """The name of the type in the caller's language, else in the other one, else its code."""
        names = [text(kind.get("cDescFR")), text(kind.get("cDescEN"))]
        if self.lang() == "en":
            names.reverse()
        return names[0] or names[1] or text(kind["cCode"])

    def _default_deadline(self, kind: Row | None, previous: date | None = None) -> date:
        start = previous if kind is not None and kind.get("cDelayFrom") == "previous_deadline" and previous else None
        try:
            return (start or clock.today()) + timedelta(days=int(kind["iDelayDays"]) if kind else 0)
        except OverflowError:
            raise AppError("invalid_date", "dDeadline") from None

    def create(self, model: str, res_id: int, payload: Mapping[str, Any]) -> Row:
        """A follow-up of a record. Defaults: the assignee is the type's default user (while active), else the caller;
        the summary is the type's name in the caller's language; the due date today + the type's delay. A reminder
        (dRemindAt) is sent once by the reminder job."""
        if model not in self.models:
            raise NotFound()
        values = self.form.apply(self.form.blank(), dict(payload))
        kind = self._type(values["cType"])
        assignee = values["cAssignedUser"]
        if not assignee and kind is not None and text(kind.get("cDefaultUser")):
            assignee = self.user_name(text(kind["cDefaultUser"]))
        return self._plan(model, res_id, values, kind, self._user(assignee or self.username()))

    def _plan(self, model: str, res_id: int, values: Row, kind: Row | None, assignee: str) -> Row:
        summary = values["cSummary"] or (self._default_summary(kind) if kind else "")
        if not summary:
            raise AppError("required", "cSummary")
        deadline = day_in(values["dDeadline"], "dDeadline") or self._default_deadline(kind)
        row = self.repo.insert(
            {
                "branch_id": self.models[model].branch_of(res_id),
                "res_model": model,
                "res_id": res_id,
                "type_code": kind["cCode"] if kind else "",
                "summary": summary,
                "note_html": body_html(values["cNote"]),
                "assigned_user": assignee,
                "deadline": deadline,
                "remind_at": ts_in(values["dRemindAt"], "dRemindAt"),
                "status": "open",
                "created_by": self.username(),
                "created_at": clock.utcnow(),
            }
        )
        return self.views([row])[0]

    def update(self, activity_id: int, payload: Mapping[str, Any]) -> Row:
        """Change an open activity (409 invalid_status once done or cancelled). A new due date, reminder or assignee
        sends the reminder again (reminded_at reset). The type and the assignee are checked only when they change."""
        current = self.get(activity_id, lock=True)
        if current["status"] != "open":
            raise AppError("invalid_status", "cStatus", status=409, detail=current["status"])
        sent = {k: v for k, v in payload.items() if k in ACTIVITY_INPUT}
        values = self.form.apply({}, sent)
        changes: Row = {}
        if "cType" in values and values["cType"].lower() != current["type_code"].lower():
            kind = self._type(values["cType"])
            changes["type_code"] = kind["cCode"] if kind else ""
        if "cSummary" in values:
            if not values["cSummary"]:
                raise AppError("required", "cSummary")
            changes["summary"] = values["cSummary"]
        if "cNote" in values:
            changes["note_html"] = body_html(values["cNote"])
        if "cAssignedUser" in values:
            name = values["cAssignedUser"] or self.username()
            if name.lower() != current["assigned_user"].lower():
                changes["assigned_user"] = self._user(name)
        if "dDeadline" in values:
            changes["deadline"] = day_in(values["dDeadline"], "dDeadline") or current["deadline"]
        if "dRemindAt" in values:
            changes["remind_at"] = ts_in(values["dRemindAt"], "dRemindAt")
        moved = any(k in changes and changes[k] != current[k] for k in ("deadline", "remind_at"))
        if moved or "assigned_user" in changes:
            changes["reminded_at"] = None
        row = self.repo.update(activity_id, changes) if changes else current
        return self.views([row])[0]

    def delete(self, activity_id: int) -> None:
        """Delete an open activity; a done or cancelled one is history (409 invalid_status)."""
        current = self.get(activity_id, lock=True)
        if current["status"] != "open":
            raise AppError("invalid_status", "cStatus", status=409, detail=current["status"])
        self.repo.delete(activity_id)

    def done(self, activity_id: int, feedback: str = "") -> Row:
        """Mark done (locked first, 409 invalid_status when not open): kept with who and when, an activity_done
        message on its record, the record's module told (on_done), and the type's next activity planned: for the next
        type's default user, else the same assignee, else (inactive) the caller.
        Returns {"activity", "next"}."""
        found = self.get(activity_id)
        lock = self.models[found["res_model"]].lock
        if lock is not None and not lock(found["res_id"]):
            raise NotFound()
        current = self.get(activity_id, lock=True)
        if current["status"] != "open":
            raise AppError("invalid_status", "cStatus", status=409, detail=current["status"])
        now = clock.utcnow()
        row = self.repo.update(
            activity_id, {"status": "done", "done_at": now, "done_by": self.username(), "feedback": text(feedback)}
        )
        body = html.escape(current["summary"]) + (("<br>" + body_html(text(feedback))) if text(feedback) else "")
        self.records.log(current["res_model"], current["res_id"], "activity_done", body, subject=current["type_code"])
        hooks = self.models[current["res_model"]]
        if hooks.on_done is not None:
            hooks.on_done(current["res_id"])
        nxt = None
        kind = self.types.find(current["type_code"]) if current["type_code"] else None
        if kind is not None and text(kind.get("cNextType")):
            follow = self.types.find(kind["cNextType"])
            if follow is not None and follow.get("lActive"):
                wanted = (text(follow.get("cDefaultUser")), current["assigned_user"], self.username())
                active = (self.user_name(name) for name in wanted if name)
                # nobody active (an API key finishes it for a user since deactivated): it stays that user's
                assignee = next((name for name in active if name), current["assigned_user"])
                values = self.form.blank()
                values["dDeadline"] = self._default_deadline(follow, current["deadline"]).isoformat()
                nxt = self._plan(current["res_model"], current["res_id"], values, follow, assignee)
        return {"activity": self.views([row])[0], "next": nxt}

    def cancel(self, activity_id: int) -> Row:
        """Cancel an open activity (kept, with who and when)."""
        current = self.get(activity_id, lock=True)
        if current["status"] != "open":
            raise AppError("invalid_status", "cStatus", status=409, detail=current["status"])
        row = self.repo.update(
            activity_id, {"status": "cancelled", "done_at": clock.utcnow(), "done_by": self.username()}
        )
        return self.views([row])[0]

    def forget(self, model: str, res_ids: Iterable[int]) -> None:
        self.repo.forget(model, list(res_ids))

    # ------------------------------------------------------------ the reminder job
    def remind_company(self) -> int:
        """The due reminders of the tenant's company: each marked sent and published once (outbox
        "activity.reminder"). Returns how many."""
        now = clock.utcnow()
        rows = self.repo.due_reminders(now)
        self.repo.mark_reminded([r["id"] for r in rows], now)
        for r in rows:
            self.publish(
                REMINDER_EVENT,
                {
                    "activity": str(r["id"]),
                    "user": r["assigned_user"],
                    "resModel": r["res_model"],
                    "resId": str(r["res_id"]),
                    "deadline": r["deadline"].isoformat(),
                    "summary": r["summary"],
                },
            )
        return len(rows)

    def send_reminders(self) -> int:
        """The job (every 5 minutes, platform): each active company in a transaction of its own."""
        sent = 0
        for company_id in self.companies():
            try:
                with tenant.use(company_id), database.unit_of_work():
                    if not capabilities.allows(company_id, REMINDER_FEATURE, "edit"):
                        continue  # rechecked at execution (decision 0040 §7, QA-38): reminders pause with the plan
                    sent += self.remind_company()
            except Exception:  # one company's failure never stops the others
                logger.exception("PowerERP: the activity reminders of company %s failed", company_id)
        return sent


@capabilities.gated(REMINDER_FEATURE, "edit")
def reminder_delivered(event: Any) -> None:
    """The handler of "activity.reminder": the in-app notification is the reminders() list (reminded_at is set);
    the e-mail to the assignee is added by the mail task (decision 0039 §2.3) by replacing this handler."""
    logger.debug("PowerERP: activity reminder %s", getattr(event, "id", event))
