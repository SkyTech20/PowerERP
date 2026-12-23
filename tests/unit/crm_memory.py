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
USERS = {"admin", "rep", "boss"}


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

    def get(self, activity_id, lock=False):
        r = self._find(activity_id)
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
    ):
        def keep(r):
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
    leads) with SOLO1, lost reason PRICE, tag BIG; activity types CALL (+2 days, then EMAIL) and EMAIL."""
    refs = ReferenceRegistry()
    exists = USERS.__contains__
    teams = TeamService(
        memory(
            [
                {"cCode": "DIRECT", "cDescFR": "Direct", "lUseLeads": True, "lActive": True, "members": []},
                {"cCode": "SOLO", "cDescFR": "Solo", "lUseLeads": False, "lActive": True, "members": []},
            ]
        ),
        refs,
        exists,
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
    user = {"name": "rep", "close": True}
    published = []
    messages = MemoryMessages()
    records = RecordLog(messages, lambda: user["name"])
    acts = MemoryActivities()
    activities = ActivityService(
        acts, types, records, exists, lambda: user["name"], publish=lambda t, p: published.append((t, p))
    )
    leads_repo = MemoryLeads()
    leads = LeadService(
        leads_repo,
        masters,
        records,
        activities,
        Numbering(),
        {"user_exists": exists, "customer": lambda code: None, "currency": lambda: "CAD"},
        lambda: user["name"],
        lambda: bool(user["close"]),
    )
    activities.register_model(
        "crm_leads", RecordModel(branch_of=leads_repo.branch_of, on_done=leads.activity_done, labels=leads.labels)
    )
    return {
        "leads": leads,
        "activities": activities,
        "records": records,
        "messages": messages,
        "acts": acts,
        "masters": masters,
        "user": user,
        "published": published,
        "now": clock.utcnow,
    }
