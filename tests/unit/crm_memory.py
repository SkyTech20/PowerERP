"""Memory stand-ins of the CRM and records repositories (powererp/modules/crm/repository.py,
powererp/modules/records/repository.py) for the unit tests: no Flask, no database."""

from __future__ import annotations

import copy
from datetime import datetime
from decimal import Decimal

from powererp import schemas as S
from powererp.core import clock
from powererp.core.record_scope import EVERYTHING
from powererp.modules.common.registry import ReferenceRegistry
from powererp.modules.crm.service import (
    LeadService,
    LostReasonService,
    StageService,
    TagService,
    TeamService,
    UtmService,
)
from powererp.modules.records.service import ActivityService, ActivityTypeService, RecordLog, RecordModel, ts_out
from tests.unit.helpers import Numbering, memory

TS_FIELDS = [f for f, k in S.LEAD_EXTRA.items() if k == "ts"]
USERS = {"admin", "rep", "boss"}  # the active users of the account; a test adds or removes some in build()["users"]


def _seen(row, access):
    """The Access of the activities (records/repository.py); a condition is here a function of the row id."""
    if access is None or row["assigned_user"].lower() == access[0].lower():
        return True
    visible = access[1]
    return row["res_model"] in visible and (
        visible[row["res_model"]] is None or visible[row["res_model"]](row["res_id"])
    )


class MemoryMessages:
    def __init__(self):
        self.rows = []

    def add(self, values, changes=()):
        mid = len(self.rows) + 1
        self.rows.append({"id": mid, "author_name": "", "author_email": "", **values, "changes": list(changes)})
        return mid

    def of_record(self, res_model, res_id, before=None, limit=50):
        rows = [r for r in self.rows if (r["res_model"], r["res_id"]) == (res_model, res_id)]
        if before is not None:
            at, mid = before
            rows = [r for r in rows if r["created_at"] < at or (r["created_at"] == at and r["id"] < mid)]
        rows.sort(key=lambda r: (r["created_at"], r["id"]), reverse=True)
        return copy.deepcopy(rows[:limit])

    def forget(self, res_model, res_ids):
        self.rows = [r for r in self.rows if not (r["res_model"] == res_model and r["res_id"] in res_ids)]


class MemoryActivities:
    def __init__(self):
        self.rows = []

    def insert(self, values):
        row = {
            "id": len(self.rows) + 1,
            "reminded_at": None,
            "done_at": None,
            "done_by": "",
            "feedback": "",
            **values,
        }
        self.rows.append(row)
        return copy.deepcopy(row)

    def _find(self, activity_id):
        return next((r for r in self.rows if r["id"] == activity_id), None)

    def get(self, activity_id, lock=False, access=None):
        r = self._find(activity_id)
        if r is not None and not _seen(r, access):
            return None
        return copy.deepcopy(r) if r else None

    def update(self, activity_id, values):
        r = self._find(activity_id)
        r.update(values)
        return copy.deepcopy(r)

    def delete(self, activity_id):
        self.rows = [r for r in self.rows if r["id"] != activity_id]

    def forget(self, res_model, res_ids):
        self.rows = [r for r in self.rows if not (r["res_model"] == res_model and r["res_id"] in res_ids)]

    def search(
        self,
        *,
        user=None,
        statuses=("open",),
        due="",
        today=None,
        res_model="",
        res_ids=None,
        day_from=None,
        day_to=None,
        page=1,
        size=50,
        models=None,
        access=None,
        reminded=False,
    ):
        def keep(r):
            if not _seen(r, access) or (models is not None and r["res_model"] not in models):
                return False
            if reminded and r["reminded_at"] is None:
                return False
            if user is not None and r["assigned_user"].lower() != user.lower():
                return False
            if statuses and r["status"] not in statuses:
                return False
            if due == "overdue" and not r["deadline"] < today:
                return False
            if due == "today" and r["deadline"] != today:
                return False
            if due == "planned" and not r["deadline"] > today:
                return False
            return not (res_model and r["res_model"] != res_model)

        rows = sorted((r for r in self.rows if keep(r)), key=lambda r: (r["deadline"], r["id"]))
        return len(rows), copy.deepcopy(rows[(page - 1) * size : page * size])

    def of_record(self, res_model, res_id, before=None, limit=50):
        rows = [r for r in self.rows if (r["res_model"], r["res_id"]) == (res_model, res_id)]
        if before is not None:
            at, aid = before
            rows = [r for r in rows if r["created_at"] < at or (r["created_at"] == at and r["id"] < aid)]
        return copy.deepcopy(sorted(rows, key=lambda r: (r["created_at"], r["id"]), reverse=True)[:limit])

    def next_open(self, res_model, res_ids):
        out = {}
        for r in sorted(self.rows, key=lambda r: (r["deadline"], r["id"])):
            if r["res_model"] == res_model and r["res_id"] in res_ids and r["status"] == "open":
                out.setdefault(r["res_id"], copy.deepcopy(r))
        return out

    def due_reminders(self, now, limit=500):
        rows = [
            r
            for r in self.rows
            if r["status"] == "open"
            and r["remind_at"] is not None
            and r["remind_at"] <= now
            and r["reminded_at"] is None
        ]
        return copy.deepcopy(rows[:limit])

    def mark_reminded(self, ids, at):
        for r in self.rows:
            if r["id"] in ids:
                r["reminded_at"] = at


class MemoryLeads:
    """The leads in their API format (ts fields as the API text)."""

    def __init__(self):
        self.rows = []

    @staticmethod
    def _api(values):
        out = dict(values)
        for f in TS_FIELDS:
            if f in out and (out[f] is None or isinstance(out[f], datetime)):
                out[f] = ts_out(out[f])
        return out

    def get(self, no, lock=False):
        r = next((r for r in self.rows if r["iNo"] == no), None)
        return copy.deepcopy(r) if r else None

    def by_ids(self, ids):
        return {r["id"]: copy.deepcopy(r) for r in self.rows if r["id"] in ids}

    def branch_of(self, lead_id):
        return None

    def lock(self, lead_id):
        return any(r["id"] == lead_id for r in self.rows)

    def visible(self, scope):
        if scope.is_all:
            return None
        return lambda i: any(r["id"] == i and scope.allows(r["cSalesperson"], r["cTeam"]) for r in self.rows)

    def insert(self, row):
        new = {"branchId": None, **self._api(copy.deepcopy(row))}
        new["id"] = len(self.rows) + 1
        self.rows.append(new)
        return new["id"]

    def update(self, lead_id, changes):
        r = next(r for r in self.rows if r["id"] == lead_id)
        r.update(self._api(copy.deepcopy(dict(changes))))

    def delete(self, lead_id):
        self.rows = [r for r in self.rows if r["id"] != lead_id]

    def board(self, team, salesperson, scope=EVERYTHING):
        return [
            copy.deepcopy(r)
            for r in self.rows
            if r["cType"] == "opportunity"
            and r["cStatus"] == "open"
            and r["lActive"]
            and (not team or r["cTeam"] == team)
            and scope.allows(r["cSalesperson"], r["cTeam"])
        ]

    def funnel(self, team, salesperson, scope=EVERYTHING):
        out = {}
        for r in self.board(team, salesperson, scope):
            zero = {
                "stage": r["cStage"],
                "currency": r["cCurrency"],
                "n": 0,
                "revenue": Decimal(0),
                "weighted": Decimal(0),
            }
            g = out.setdefault((r["cStage"], r["cCurrency"]), zero)
            revenue = Decimal(r["dExpectedRevenue"] or 0)
            g["n"] += 1
            g["revenue"] += revenue
            g["weighted"] += revenue * Decimal(r["dProbability"] or 0) / 100
        return list(out.values())

    def won(self, start, end, team, salesperson, scope=EVERYTHING):
        out = {}
        for r in self.rows:
            if r["cStatus"] == "won" and scope.allows(r["cSalesperson"], r["cTeam"]):
                g = out.setdefault(r["cCurrency"], {"currency": r["cCurrency"], "n": 0, "by_order": 0, "revenue": 0})
                g["n"] += 1
                g["by_order"] += 1 if r["iWonOrder"] else 0
                g["revenue"] += Decimal(r["dExpectedRevenue"] or 0)
        return list(out.values())

    def ids(self):
        return [r["id"] for r in self.rows]

    def clear(self):
        self.rows = []


def build():
    """The CRM services on memory repositories: team DIRECT (leads) with NEW / PROPOSAL / WON, team SOLO (no
    leads) with SOLO1, lost reason PRICE, tag BIG; activity types CALL (+2 days, then EMAIL) and EMAIL. The caller is user["name"]
    (its language user["lang"], its record scope user["scope"]); customers: the rows of customers(code), those with
    "hidden" are outside its customer scope; created: the payloads given to the customers service."""
    refs = ReferenceRegistry()
    users = set(USERS)

    def user_name(name):
        return next((u for u in users if u.lower() == name.lower()), "")

    team = {"cLeader": "", "dMonthlyTarget": "", "lActive": True, "members": []}
    teams = TeamService(
        memory(
            [
                {**team, "cCode": "DIRECT", "cDescFR": "Direct", "lUseLeads": True},
                {**team, "cCode": "SOLO", "cDescFR": "Solo", "lUseLeads": False},
            ]
        ),
        refs,
        user_name,
    )
    stage = {"cDescFR": "", "cDescEN": "", "lFold": False, "cRequirements": "", "lActive": True}
    stages = StageService(
        memory(
            [
                {**stage, "cCode": "NEW", "cTeam": "DIRECT", "iSeq": 10, "lWon": False, "dDefaultProbability": "10"},
                {
                    **stage,
                    "cCode": "PROPOSAL",
                    "cTeam": "DIRECT",
                    "iSeq": 20,
                    "lWon": False,
                    "dDefaultProbability": "40",
                },
                {**stage, "cCode": "WON", "cTeam": "DIRECT", "iSeq": 90, "lWon": True, "dDefaultProbability": "100"},
                {**stage, "cCode": "SOLO1", "cTeam": "SOLO", "iSeq": 10, "lWon": False, "dDefaultProbability": "20"},
            ]
        ),
        refs,
        teams,
    )
    masters = {
        "teams": teams,
        "stages": stages,
        "tags": TagService(memory([{"cCode": "BIG", "lActive": True}]), refs),
        "lost_reasons": LostReasonService(memory([{"cCode": "PRICE", "lActive": True}]), refs),
        "sources": UtmService(memory([]), refs, "utm_source"),
        "mediums": UtmService(memory([]), refs, "utm_medium"),
        "campaigns": UtmService(memory([]), refs, "utm_campaign"),
    }
    kind = {"cDescEN": "", "cDelayFrom": "today", "cDefaultUser": "", "cIcon": "", "lActive": True}
    types = ActivityTypeService(
        memory(
            [
                {
                    **kind,
                    "cCode": "CALL",
                    "cDescFR": "Appel",
                    "cCategory": "call",
                    "iDelayDays": 2,
                    "cNextType": "EMAIL",
                },
                {
                    **kind,
                    "cCode": "EMAIL",
                    "cDescFR": "Courriel",
                    "cCategory": "email",
                    "iDelayDays": 1,
                    "cNextType": "",
                },
            ]
        )
    )
    user = {"name": "rep", "close": True, "lang": "fr", "scope": EVERYTHING, "customers": True}
    customers = {}
    created = []

    def customer(code):
        found = customers.get(code.upper())
        return None if found is None or found.get("hidden") else found

    def create_customer(payload):
        created.append(payload)
        contacts = [{**c, "cUid": f"uid-{n}"} for n, c in enumerate(payload.get("contacts", []), 1)]
        row = {**payload, "cCode": f"C-{len(created):05d}", "contacts": contacts}
        customers[row["cCode"]] = row
        return row

    published = []
    messages = MemoryMessages()
    records = RecordLog(messages, lambda: user["name"])
    acts = MemoryActivities()
    activities = ActivityService(
        acts,
        types,
        records,
        user_name,
        lambda: user["name"],
        publish=lambda t, p: published.append((t, p)),
        lang=lambda: user["lang"],
    )
    leads_repo = MemoryLeads()
    leads = LeadService(
        leads_repo,
        masters,
        records,
        activities,
        Numbering(),
        {
            "user_name": user_name,
            "customer": customer,
            "currency": lambda: "CAD",
            "decimals": lambda currency: {"JPY": 0, "KWD": 3}.get(currency, 2),
            "can_create_customer": lambda: bool(user["customers"]),
            "create_customer": create_customer,
        },
        lambda: user["name"],
        lambda: bool(user["close"]),
    )
    leads.record_scope = lambda: user["scope"]
    activities.register_model(
        "crm_leads",
        RecordModel(
            branch_of=leads_repo.branch_of,
            lock=leads_repo.lock,
            on_done=leads.activity_done,
            labels=leads.labels,
            visible=lambda: leads_repo.visible(leads.record_scope()),
        ),
    )
    return {
        "leads": leads,
        "activities": activities,
        "records": records,
        "messages": messages,
        "acts": acts,
        "masters": masters,
        "user": user,
        "users": users,
        "customers": customers,
        "created": created,
        "types": types,
        "leads_repo": leads_repo,
        "published": published,
        "now": clock.utcnow,
    }
