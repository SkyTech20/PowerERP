"""CRM services (docs/decisions/0039 §2, 0041 §2): the masters and the leads / opportunities.

Masters (CrudService): teams (+ members), stages (cTeam empty = every team), tags, lost reasons, UTM sources /
mediums / campaigns. A master a lead names cannot be deleted (409 in_use).

LeadService (container "crm"), one row per lead or opportunity (cType; converting updates the same row):
    create / update / delete, move(no, stage), convert(no, ...), win(no), lose(no, reason, note), restore(no)
    mark_won(no, order_id) -> "won" | "already_won"   the quotes / orders wave: an order confirmed wins it once
    for_quote(no)                                     the quotes wave: what a quotation takes from the opportunity
    pipeline(team, salesperson), funnel(team, salesperson), won_report(...)
Rules: a stage must be one of the lead's team (or of every team): 422 stage_not_in_team/cStage. A won stage makes it
won (probability 100), leaving it reopens. Losing needs a reason (always, 0041 §2.1): 422 required/cLostReason. Every
status change locks the row first and checks the status on what it read (decision 0003): 409 invalid_status. Winning
by an order happens once (iWonOrder): a second order changes nothing. The changes of the tracked fields are written
on the record's chatter (a "tracking" message).
Record scope (decision 0039 §5, powererp/core/record_scope.py): every route of a lead reads through the caller's scope
(`record_scope`, set by the module: own / team / all): the list, the kanban and the won report are filtered in SQL, one
lead outside it answers 404 not_found (never 403). What the service reads back after its own write (the answer of a
create, of a change that hands the lead to someone else) and the system's calls (mark_won by an order, an activity done,
the labels) do not go through it.
Hardening (decision 0045): iVersion rises with every change of the lead and a PUT from an older one is 409 stale_version
(C1); a reference is checked only when it changes, so a lead of a team or a user since deactivated can still be saved
(C6); convert() can create the customer (C8).
"""

from __future__ import annotations

import copy
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any

from powererp import schemas as S
from powererp.core import clock, versioning
from powererp.core.errors import AppError, NotFound
from powererp.core.record_scope import EVERYTHING, RecordScope
from powererp.core.values import round_half_up, text
from powererp.modules.common.crud import CrudService
from powererp.modules.common.forms import RecordForm, Row
from powererp.modules.common.registry import ReferenceRegistry
from powererp.modules.sales.normalize import normalize_phone
from powererp.store import Store

from ..records.service import ActivityService, RecordLog, limit_in, page_in, period_in
from .repository import SORTS, LeadRepository

MODEL = "crm_leads"  # res_model of the leads' messages and activities
SEQUENCE = "CRM_LEAD"
MAX_PAGE = 200
# the fields whose changes are written on the chatter (API name -> i18n key of the label)
TRACKED = {
    "cType": "crm.lead.cType",
    "cStage": "crm.lead.cStage",
    "cStatus": "crm.lead.cStatus",
    "cTeam": "crm.lead.cTeam",
    "cSalesperson": "crm.lead.cSalesperson",
    "cCustomer": "crm.lead.cCustomer",
    "dExpectedRevenue": "crm.lead.dExpectedRevenue",
    "dProbability": "crm.lead.dProbability",
    "dExpectedClose": "crm.lead.dExpectedClose",
    "cLostReason": "crm.lead.cLostReason",
}
# what PUT may not change (the routes of their own do: convert, stage, win / lose / restore)
READ_ONLY = ("cType",)
CURRENCY = re.compile(r"^[A-Z]{3}$")
MAX_TEXT = {"cName": 200, "cNotes": 10_000}  # the longest texts taken (422 out_of_range, detail "0..200")
MAX_NOTE = 10_000  # the longest note typed on a lead
CREATING = "*"  # the customer of a lead while convert() creates it (never seen: the same transaction)
CONVERT_ACTIONS = ("create", "link", "none")
# the prospect's fields a customer made from it takes as they are
TO_CUSTOMER = ("cAddress1", "cAddress2", "cCity", "cProvince", "cZipCode", "cCountry", "cEmail", "cCurrency", "cTeam")


def _money(value: Decimal, places: int) -> str:
    """A total, rounded half up to the decimals of its currency (0045 C7, 0004)."""
    return f"{round_half_up(value, places):.{places}f}"


# the last column of the kanban: the cards without a usable stage (nothing can be moved into it)
NO_STAGE: Row = {"cCode": "", "cDescFR": "", "cDescEN": "", "lFold": False, "lWon": False, "lActive": False}


# ---------------------------------------------------------------- masters
class CrmMasterService(CrudService):
    """A code list of the CRM. `used_by`: (lead field, refs kind) checked before a delete."""

    used_kind = ""
    schema: dict[str, Any] = S.CRM_REASON

    def __init__(self, repo: Store, refs: ReferenceRegistry, defaults: Row | None = None) -> None:
        super().__init__(repo, self.schema, {"lActive": True, **(defaults or {})})
        self.refs = refs

    def before_delete(self, row: Row) -> None:
        if self.used_kind:
            self.refs.check(self.used_kind, row["cCode"])

    def active(self, code: str, field: str) -> Row:
        """The active record of this code: 422 unknown_ref/<field> otherwise."""
        found = self.find(code) if text(code) else None
        if found is None or not found.get("lActive"):
            raise AppError("unknown_ref", field)
        return found


class TeamService(CrmMasterService):
    schema = S.CRM_TEAM
    children = {"members": S.CRM_TEAM_MEMBER}
    used_kind = "crm_team"

    def __init__(self, repo: Store, refs: ReferenceRegistry, user_name: Callable[[str], str]) -> None:
        """user_name(name): the name of the active user of the account as its account writes it, "" when unknown."""
        super().__init__(repo, refs, {"lUseLeads": True, "iSeq": 10})
        self.user_name = user_name

    def keep_child(self, key: str, line: Row) -> bool:
        return bool(text(line.get("cUser")))

    def validate(self, row: Row, is_new: bool) -> None:
        seen = set()
        for m in row.get("members", []):
            if m["cUser"].lower() in seen:
                raise AppError("duplicate", "members", detail=m["cUser"])
            seen.add(m["cUser"].lower())
            if m["iCapacity"] < 0:
                raise AppError("negative", "members", detail=m["cUser"])
        if row["dMonthlyTarget"] and Decimal(row["dMonthlyTarget"]) < 0:
            raise AppError("negative", "dMonthlyTarget")

    def _fill(self, row: Row, payload: Row, is_new: bool) -> Row:
        """The leader and the members must be active users, unless they were already in the team (0045 C6)."""
        known = {} if is_new else {u.lower(): u for u in (row["cLeader"], *(m["cUser"] for m in row["members"])) if u}
        super()._fill(row, payload, is_new)

        def name_of(user: str, field: str) -> str:
            found = known.get(user.lower()) or self.user_name(user)
            if not found:
                raise AppError("unknown_ref", field, detail=user if field == "members" else None)
            return found

        if row["cLeader"]:
            row["cLeader"] = name_of(row["cLeader"], "cLeader")
        for m in row.get("members", []):
            m["cUser"] = name_of(m["cUser"], "members")
        return row

    def teams_of(self, user: str) -> list[str]:
        """The codes of the active teams this user leads or is an active member of (the `team` record scope)."""
        who = text(user).strip().lower()
        return [
            r["cCode"]
            for r in self.repo.all()
            if r.get("lActive")
            and (
                text(r.get("cLeader")).strip().lower() == who
                or any(
                    text(m.get("cUser")).strip().lower() == who and m.get("lActive", True) for m in r.get("members", [])
                )
            )
        ]


class StageService(CrmMasterService):
    schema = S.CRM_STAGE
    used_kind = "crm_stage"

    def __init__(self, repo: Store, refs: ReferenceRegistry, teams: TeamService) -> None:
        super().__init__(repo, refs, {"iSeq": 10})
        self.teams = teams

    def validate(self, row: Row, is_new: bool) -> None:
        if row["cTeam"]:
            team = self.teams.find(row["cTeam"])
            if team is None:
                raise AppError("unknown_ref", "cTeam")
            row["cTeam"] = team["cCode"]
        p = row["dDefaultProbability"]
        if p and not Decimal(0) <= Decimal(p) <= Decimal(100):
            raise AppError("out_of_range", "dDefaultProbability")

    def of_team(self, team: str) -> list[Row]:
        """The active stages a lead of this team may be in (the team's and the stages of every team), in order."""
        return [
            r
            for r in self.repo.all(lines=False)
            if r.get("lActive") and (not r["cTeam"] or r["cTeam"].lower() == team.lower())
        ]

    def in_team(self, code: str, team: str) -> Row:
        """The stage `code` for a lead of `team`: 422 unknown_ref/cStage, stage_not_in_team/cStage."""
        stage = self.find(code) if text(code) else None
        if stage is None or not stage.get("lActive"):
            raise AppError("unknown_ref", "cStage")
        if stage["cTeam"] and stage["cTeam"].lower() != team.lower():
            raise AppError("stage_not_in_team", "cStage", detail=stage["cTeam"])
        return stage

    def first(self, team: str, won: bool = False) -> Row | None:
        """The first stage of the team that is (won=True) or is not a won stage."""
        return next((s for s in self.of_team(team) if bool(s.get("lWon")) == won), None)


class TagService(CrmMasterService):
    schema = S.CRM_TAG
    used_kind = "crm_tag"


class LostReasonService(CrmMasterService):
    used_kind = "crm_lost_reason"


class UtmService(CrmMasterService):
    def __init__(self, repo: Store, refs: ReferenceRegistry, kind: str) -> None:
        super().__init__(repo, refs)
        self.used_kind = kind


# ---------------------------------------------------------------- leads
def email_norm(value: str) -> str:
    return text(value).strip().lower()


# the leads and the customers compare their phones with one rule, or the same phone would not match
phone_norm = normalize_phone


def check_length(value: str, field: str, longest: int) -> None:
    """422 out_of_range/<field> (detail "0..200") for a text longer than `longest`."""
    if len(value) > longest:
        raise AppError("out_of_range", field, detail=f"0..{longest}")


def _same(a: Any, b: Any) -> bool:
    return text(a).lower() == text(b).lower()


class LeadService:
    def __init__(
        self,
        repo: LeadRepository,
        masters: Mapping[str, CrmMasterService],
        records: RecordLog,
        activities: ActivityService,
        numbering: Any,
        refs: Mapping[str, Callable[..., Any]],
        username: Callable[[], str],
        can_close: Callable[[], bool],
    ) -> None:
        """masters: teams, stages, tags, lost_reasons, sources, mediums, campaigns; refs: user_name(name) -> the name of
        the active user, "" when unknown, customer(code) -> row | None (None too outside the caller's customer scope),
        currency() -> the company's currency, decimals(currency) -> its decimals, can_create_customer() -> bool,
        create_customer(payload) -> row (the customers service), optionally contacts_limit(adding) (the plan's limit
        of active contacts: 409 limit_reached); can_close() -> the caller has
        crm.pipeline:close (winning or reopening through a stage needs it, as /win and /restore do)."""
        self.repo = repo
        self.teams: TeamService = masters["teams"]  # type: ignore[assignment]
        self.stages: StageService = masters["stages"]  # type: ignore[assignment]
        self.masters = masters
        self.records = records
        self.activities = activities
        self.numbering = numbering
        self.refs = refs
        self.username = username
        self.can_close = can_close
        self.form = RecordForm(S.LEAD, {"cType": "", "cConsent": "none", "cPriority": "0"})
        # the automation of wave W2 (task C, assign.py / scoring.py): scorer(row) -> the lead's score (None: leave
        # it); after_create: what runs on a new lead (the assignment rules)
        self.scorer: Callable[[Row], int | None] | None = None
        self.after_create: list[Callable[[Row], None]] = []
        # the caller's record scope (own / team / all; the module sets current_record_scope with the CRM teams)
        self.record_scope: Callable[[], RecordScope] = lambda: EVERYTHING
        # the number of open possible duplicates of leads by their ids (crm_data sets it; {} without the feature)
        self.duplicate_counts: Callable[[Sequence[int]], dict[int, int]] | None = None

    # ------------------------------------------------------------ views
    def view(self, row: Row, full: bool = True) -> Row:
        out = {k: v for k, v in row.items() if k != "id"}
        if full:
            out["nextActivity"] = self.activities.next_open(MODEL, [row["id"]]).get(row["id"])
        return out

    def card(self, row: Row) -> Row:
        """The light view of a kanban card."""
        keys = ("iNo", "cName", "cPartnerName", "cCustomer", "cSalesperson", "cPriority", "iColor", "cStage")
        return {
            **{k: row[k] for k in keys},
            "dExpectedRevenue": row["dExpectedRevenue"],
            "cCurrency": row["cCurrency"],
            "dProbability": row["dProbability"],
            "dExpectedClose": row["dExpectedClose"],
            "tags": row.get("tags", []),
            "score": int(row.get("score") or 0),
            "iDuplicates": int(row.get("iDuplicates") or 0),
            "nextActivity": row.get("nextActivity"),
        }

    def _with_next(self, rows: list[Row]) -> list[Row]:
        """nextActivity on each row: its earliest open activity, None without one (0046 D3), in one query."""
        found = self.activities.next_open(MODEL, [int(r["id"]) for r in rows])
        for r in rows:
            r["nextActivity"] = found.get(int(r["id"]))
        return rows

    def _with_duplicates(self, rows: list[Row]) -> list[Row]:
        """iDuplicates on each row: its open possible duplicates (0 without crm_data or its feature)."""
        counts = self.duplicate_counts([int(r["id"]) for r in rows]) if self.duplicate_counts and rows else {}
        for r in rows:
            r["iDuplicates"] = int(counts.get(int(r["id"]), 0))
        return rows

    def _find(self, no: int, lock: bool = False) -> Row:
        """The lead, whatever the caller's record scope (404 when unknown or outside the caller's branches)."""
        row = self.repo.get(no, lock=lock)
        if row is None:
            raise NotFound()
        return row

    def find_unscoped(self, no: int) -> Row:
        """The lead without the record scope, for the module's own writes (the web form's new lead, which the
        assignment may give to someone outside the scope of the browser's session)."""
        return self._find(no)

    def get(self, no: int, lock: bool = False) -> Row:
        """The lead through the caller's record scope: 404 outside it, so its existence does not leak."""
        row = self._find(no, lock=lock)
        if not self.record_scope().allows(row["cSalesperson"], row["cTeam"]):
            raise NotFound()
        return row

    def item(self, no: int) -> Row:
        return self.view(self.get(no))

    def search(self, args: Mapping[str, str]) -> dict[str, Any]:
        """?type=&team=&stage=&salesperson=&status=&active=&q=&tag=&sort=&page=&size= (SQL paging, at most 200)."""
        page, size = page_in(args, 25)
        sort = text(args.get("sort")) or "-iNo"
        if sort.lstrip("-") not in SORTS:
            raise AppError("invalid_choice", "sort")
        active = text(args.get("active")).lower()
        filters = {
            "type": text(args.get("type")),
            "team": text(args.get("team")),
            "stage": text(args.get("stage")),
            "salesperson": text(args.get("salesperson")),
            "status": text(args.get("status")),
            "active": None if active in ("", "all") else active in ("1", "true", "yes"),
            "q": text(args.get("q")),
            "tag": text(args.get("tag")),
        }
        if filters["type"] and filters["type"] not in S.LEAD_TYPES:
            raise AppError("invalid_choice", "type")
        if filters["status"] and filters["status"] not in S.LEAD_STATUSES:
            raise AppError("invalid_choice", "status")
        total, rows = self.repo.search(filters, page, size, sort, scope=self.record_scope())
        items = [self.view(r, full=False) for r in self._with_next(self._with_duplicates(rows))]
        return {"total": total, "page": page, "size": size, "items": items}

    # ------------------------------------------------------------ checks shared by create / update / convert
    def _team(self, row: Row, before: Row | None = None) -> Row | None:
        """The lead's team, active when the lead enters it (one it was already in may be inactive since)."""
        if not row["cTeam"]:
            return None
        if before is not None and _same(row["cTeam"], before["cTeam"]):
            row["cTeam"] = before["cTeam"]
            return self.teams.find(row["cTeam"])
        team = self.teams.active(row["cTeam"], "cTeam")
        row["cTeam"] = team["cCode"]
        return team

    def _check_refs(self, row: Row, before: Row | None) -> None:
        """The other fields. A reference is checked only when it changes (0045 C6)."""
        for field, longest in MAX_TEXT.items():
            if before is None or row[field] != before[field]:
                check_length(row[field], field, longest)
        if before is not None:
            for field in ("cSalesperson", "cCustomer", "cSource", "cMedium", "cCampaign"):
                if _same(row[field], before[field]):
                    row[field] = before[field]  # the same one typed in another case
        if row["cSalesperson"] and (before is None or row["cSalesperson"] != before["cSalesperson"]):
            row["cSalesperson"] = self.refs["user_name"](row["cSalesperson"])
            if not row["cSalesperson"]:
                raise AppError("unknown_ref", "cSalesperson")
        if row["cCustomer"] and (before is None or row["cCustomer"] != before["cCustomer"]):
            customer = self.refs["customer"](row["cCustomer"])
            if customer is None:
                raise AppError("unknown_ref", "cCustomer")
            row["cCustomer"] = customer["cCode"]
            if not row["cPartnerName"]:
                row["cPartnerName"] = text(customer.get("cName"))
        for field, key in (("cSource", "sources"), ("cMedium", "mediums"), ("cCampaign", "campaigns")):
            if row[field] and (before is None or row[field] != before[field]):
                row[field] = self.masters[key].active(row[field], field)["cCode"]
        tags = []
        for tg in row.get("tags", []):
            code = text(tg.get("cTag"))
            if not code:
                continue
            found = self.masters["tags"].find(code)
            if found is None:
                raise AppError("unknown_ref", "tags", detail=code)
            if found["cCode"] not in tags:
                tags.append(found["cCode"])
        row["tags"] = [{"cTag": c} for c in tags]
        row["cCurrency"] = (row["cCurrency"] or self.refs["currency"]()).upper()
        if not CURRENCY.match(row["cCurrency"]):
            raise AppError("invalid_value", "cCurrency")
        for field in ("dExpectedRevenue", "dRecurringRevenue"):
            if row[field] and Decimal(row[field]) < 0:
                raise AppError("negative", field)
        p = row["dProbability"]
        if p and not Decimal(0) <= Decimal(p) <= Decimal(100):
            raise AppError("out_of_range", "dProbability")
        row["cEmailNorm"] = email_norm(row["cEmail"])
        row["cPhoneNorm"] = phone_norm(row["cPhone"] or row["cMobile"])

    @staticmethod
    def _tags_in(payload: Mapping[str, Any]) -> list[Row]:
        """The tags sent, [{"cTag": code}] (null or absent: none); 422 invalid_value/tags for anything else."""
        tags = payload.get("tags")
        if tags is None:
            return []
        if not isinstance(tags, list) or not all(isinstance(tg, Mapping) for tg in tags):
            raise AppError("invalid_value", "tags")
        return tags

    def _first_stage(self, team: str) -> Row | None:
        """The stage of an opportunity that enters `team`: its first open one, 422 required/cStage when it has none
        (0045 C6). Without a team: None when no stage is every team's."""
        stage = self.stages.first(team)
        if stage is None and team:
            raise AppError("required", "cStage")
        return stage

    def _default_probability(self, row: Row, stage: Row | None) -> str:
        """The automatic probability: the stage's default (the predictive scoring of 0039 §2.8 comes later)."""
        return text(stage.get("dDefaultProbability")) if stage else ""

    def _check_close(self, status: str, stage: Row | None) -> None:
        """Entering a won stage wins the lead and leaving one reopens a won lead: both are closing it, which needs
        crm.pipeline:close like /win and /restore (0041 §2.5). Without it: 403 forbidden, detail close_required."""
        to_won = stage is not None and bool(stage.get("lWon"))
        if to_won != (status == "won") and (to_won or status == "won") and not self.can_close():
            raise AppError("forbidden", "cStage", status=403, detail="close_required")

    def _enter_stage(self, row: Row, stage: Row | None, now: datetime) -> None:
        """Put the lead in `stage`: a won stage wins it; leaving a won stage reopens it."""
        before_stage = row["cStage"]
        row["cStage"] = stage["cCode"] if stage else ""
        if row["cStage"] != before_stage:
            row["dStageChanged"] = now
        row["dAutoProbability"] = self._default_probability(row, stage)
        if stage is not None and stage.get("lWon"):
            if row["cStatus"] != "won":
                self._close(row, "won", now)
        elif row["cStatus"] == "won":
            self._reopen(row)
        if row["cStatus"] == "open" and not row["lProbabilityManual"]:
            row["dProbability"] = row["dAutoProbability"]

    def _close(self, row: Row, status: str, now: datetime) -> None:
        row["cStatus"] = status
        row["dClosed"] = now
        row["cClosedBy"] = self.username()
        row["dProbability"] = "100" if status == "won" else "0"
        if status == "lost":
            row["lActive"] = False

    def _reopen(self, row: Row) -> None:
        row["cStatus"] = "open"
        row["lActive"] = True
        row["dClosed"] = None
        row["cClosedBy"] = ""
        row["cLostReason"] = ""
        row["cCloseNote"] = ""
        row["iWonOrder"] = 0
        if not row["lProbabilityManual"]:
            row["dProbability"] = row["dAutoProbability"]

    @staticmethod
    def _prospect(row: Row) -> bool:
        """An open, active lead with no customer: a contact of the plan's limit (decision 0041 §2.2)."""
        return row.get("cStatus") == "open" and bool(row.get("lActive")) and not row.get("cCustomer")

    def _score(self, row: Row) -> None:
        score = self.scorer(row) if self.scorer is not None else None
        if score is not None:
            row["score"] = score

    def _save(self, before: Row, after: Row) -> Row:
        self._score(after)
        limit = self.refs.get("contacts_limit")
        if limit is not None and self._prospect(after) and not self._prospect(before):
            limit(1)  # the customer cleared, a lost one restored, a won one reopened: one more contact (409)
        changes = {k: v for k, v in after.items() if k not in ("id", "branchId") and before.get(k) != v}
        if changes:
            if set(changes) != {"score"}:  # a recomputed score alone is not a change of the lead (0045 C1)
                changes[versioning.FIELD] = versioning.bump(after)
            self.repo.update(before["id"], changes)
            self.records.track(MODEL, before["id"], before, after, TRACKED)
        return self._find(after["iNo"])  # a change may hand it to someone outside the caller's scope

    # ------------------------------------------------------------ create, update, delete
    def create(self, payload: Mapping[str, Any], created_by: str | None = None) -> Row:
        """A lead or an opportunity (cType; default: a lead, an opportunity when its team does not use leads).
        created_by: who made it when not the caller (the public web form: "web")."""
        row = self.form.apply(self.form.blank(), dict(payload))
        row["tags"] = self._tags_in(payload)
        if not row["cName"]:
            raise AppError("required", "cName")
        team = self._team(row)
        if not row["cType"]:
            row["cType"] = "opportunity" if team is not None and not team.get("lUseLeads") else "lead"
        elif row["cType"] == "lead" and team is not None and not team.get("lUseLeads"):
            row["cType"] = "opportunity"  # the team works with opportunities only (0039 §2)
        self._check_refs(row, None)
        limit = self.refs.get("contacts_limit")
        if limit is not None and not row["cCustomer"]:  # a prospect is a contact of the Free plan's limit
            limit(1)
        now = clock.utcnow()
        row.update(
            {
                "cStatus": "open",
                "lActive": True,
                "lProbabilityManual": bool(row["dProbability"]),
                "dAutoProbability": "",
                "dCreated": now,
                "cCreatedBy": created_by or self.username(),
                "dAssigned": now if row["cSalesperson"] else None,
                "dConverted": now if row["cType"] == "opportunity" else None,
                "dStageChanged": None,
                "dLastActivity": None,
                "dClosed": None,
                "cClosedBy": "",
                "cLostReason": "",
                "cCloseNote": "",
                "iMergedInto": 0,
                "iWonOrder": 0,
                versioning.FIELD: 1,
            }
        )
        stage = None
        if row["cType"] == "opportunity":
            stage = (
                self.stages.in_team(row["cStage"], row["cTeam"]) if row["cStage"] else self._first_stage(row["cTeam"])
            )
        elif row["cStage"]:
            raise AppError("invalid_value", "cStage", detail="lead")  # a lead enters the pipeline when converted
        row["cStage"] = ""
        self._check_close(row["cStatus"], stage)
        self._enter_stage(row, stage, now)
        row["iNo"] = self.numbering.next(SEQUENCE)
        row["branchId"] = None
        row["score"] = 0
        self._score(row)
        self.repo.insert(row)
        if self.after_create:
            created = self._find(row["iNo"])
            for hook in self.after_create:
                hook(created)
        return self.view(self._find(row["iNo"]))  # the caller may have given it to someone else

    def update(self, no: int, payload: Mapping[str, Any], if_match: str | None = None) -> Row:
        """Change an open lead (locked; 409 invalid_status once won or lost: restore it first). The version read by
        the client (iVersion, or the If-Match header) must still be the lead's when it is sent: 409 stale_version. A
        stage sent moves it as POST .../stage does; lProbabilityManual false puts the automatic probability back."""
        before = self.get(no, lock=True)
        versioning.check(before, versioning.expected(payload, if_match))
        if before["cStatus"] != "open":
            raise AppError("invalid_status", "cStatus", status=409, detail=before["cStatus"])
        after = copy.deepcopy(before)
        sent = {k: v for k, v in payload.items() if k not in READ_ONLY}
        self.form.apply(after, sent)
        if "tags" in payload:
            after["tags"] = self._tags_in(payload)
        if not after["cName"]:
            raise AppError("required", "cName")
        self._team(after, before)
        self._check_refs(after, before)
        now = clock.utcnow()
        if after["cSalesperson"] != before["cSalesperson"]:
            after["dAssigned"] = now if after["cSalesperson"] else None
        if "dProbability" in sent and text(sent["dProbability"]) != before["dProbability"]:
            after["lProbabilityManual"] = bool(after["dProbability"])
        if payload.get("lProbabilityManual") is False:
            after["lProbabilityManual"] = False
        if after["cType"] == "opportunity":
            stage_sent = not _same(after["cStage"], before["cStage"])
            team_changed = after["cTeam"] != before["cTeam"]
            stage: Row | None = None
            if stage_sent:
                stage = self.stages.in_team(after["cStage"], after["cTeam"]) if after["cStage"] else None
                if stage is None:
                    stage = self._first_stage(after["cTeam"]) if team_changed else self.stages.first(after["cTeam"])
            elif team_changed:  # its stage may not be one of the new team: the team's first one then
                current = self.stages.find(before["cStage"]) if before["cStage"] else None
                fits = (
                    current is not None
                    and bool(current.get("lActive"))
                    and (not current["cTeam"] or _same(current["cTeam"], after["cTeam"]))
                )
                stage = current if fits else self._first_stage(after["cTeam"])
            after["cStage"] = before["cStage"]
            if stage_sent or team_changed:
                self._check_close(before["cStatus"], stage)
                self._enter_stage(after, stage, now)
        elif after["cStage"]:
            raise AppError("invalid_value", "cStage", detail="lead")
        if not after["lProbabilityManual"] and after["cStatus"] == "open":
            after["dProbability"] = after["dAutoProbability"]
        return self.view(self._save(before, after))

    def delete(self, no: int) -> None:
        """Delete a lead with its messages and activities; one won by an order is kept (409 in_use)."""
        row = self.get(no, lock=True)
        if row["iWonOrder"]:
            raise AppError("in_use", status=409)
        self.records.forget(MODEL, [row["id"]])
        self.activities.forget(MODEL, [row["id"]])
        self.repo.delete(row["id"])

    # ------------------------------------------------------------ pipeline actions
    def move(self, no: int, stage_code: str) -> Row:
        """Drag and drop on the kanban: an open or won opportunity to a stage of its team. A won stage wins it,
        another stage reopens a won one. A lead (convert it first) or a lost one: 409 invalid_status."""
        if not text(stage_code):
            raise AppError("required", "cStage")
        before = self.get(no, lock=True)
        if before["cType"] != "opportunity" or before["cStatus"] == "lost":
            raise AppError("invalid_status", "cStatus", status=409, detail=before["cStatus"])
        if before["iWonOrder"]:  # won by an order: the order is the evidence (0041 §2.5)
            raise AppError("invalid_status", "cStatus", status=409, detail="won_by_order")
        stage = self.stages.in_team(stage_code, before["cTeam"])
        self._check_close(before["cStatus"], stage)
        after = copy.deepcopy(before)
        self._enter_stage(after, stage, clock.utcnow())
        return self.view(self._save(before, after))

    def convert(self, no: int, payload: Mapping[str, Any]) -> Row:
        """Qualify a lead into an opportunity (same row: number, chatter and activities stay): optional cTeam,
        cSalesperson, cStage (default: the first stage of its team). `action` (0045 C8): link (to the existing
        customer cCustomer), create (the customer is made from the prospect, in this transaction; cPartnerName: its
        name, else the lead's) or none; absent: link when cCustomer is sent, else none."""
        before = self.get(no, lock=True)
        if before["cType"] != "lead" or before["cStatus"] != "open":
            raise AppError("invalid_status", "cType", status=409, detail=f"{before['cType']}/{before['cStatus']}")
        action = text(payload.get("action")) or ("link" if text(payload.get("cCustomer")) else "none")
        if action not in CONVERT_ACTIONS:
            raise AppError("invalid_choice", "action")
        if action == "create":
            if not self.refs["can_create_customer"]():
                raise AppError("forbidden", "action", status=403)
            if before["cCustomer"]:
                raise AppError("invalid_status", "cCustomer", status=409, detail=before["cCustomer"])
        after = copy.deepcopy(before)
        taken = ("cTeam", "cSalesperson", *{"link": ("cCustomer",), "create": ("cPartnerName",)}.get(action, ()))
        self.form.apply(after, {k: v for k, v in payload.items() if k in taken})
        if action == "link" and not after["cCustomer"]:
            raise AppError("required", "cCustomer")
        if action == "create" and not after["cPartnerName"]:
            raise AppError("required", "cPartnerName")
        self._team(after, before)
        self._check_refs(after, before)
        now = clock.utcnow()
        if after["cSalesperson"] != before["cSalesperson"]:
            after["dAssigned"] = now if after["cSalesperson"] else None
        stage_code = text(payload.get("cStage"))
        stage = self.stages.in_team(stage_code, after["cTeam"]) if stage_code else self._first_stage(after["cTeam"])
        self._check_close(before["cStatus"], stage)
        if action == "create":  # last: everything else was accepted (a refusal rolls the request back anyway)
            # the prospect stops counting in the contacts limit first: the customer takes its place (0045 C8). The
            # limit is still checked under the lock of the company, so another creation cannot take that place
            self.repo.update(before["id"], {"cCustomer": CREATING})
            customer = self.refs["create_customer"](self._customer_of(after))
            after["cCustomer"] = customer["cCode"]
            contacts = customer.get("contacts") or []
            after["cContactUid"] = text(contacts[0].get("cUid")) if contacts else ""
        after["cType"] = "opportunity"
        after["dConverted"] = now
        self._enter_stage(after, stage, now)
        return self.view(self._save(before, after))

    @staticmethod
    def _customer_of(lead: Row) -> Row:
        """The customer a prospect becomes, for the customers service (an empty field takes the service's default)."""
        lang = lead["cLang"].lower()[:2]
        out = {
            "cName": lead["cPartnerName"],
            "cPhone": lead["cPhone"] or lead["cMobile"],
            "cSalesperson": lead["cSalesperson"],
            "cLang": lang if lang in S.LANGS else "",
            **{f: lead[f] for f in TO_CUSTOMER},
        }
        out = {k: v for k, v in out.items() if v}
        if lead["cContactName"]:
            contact = {f: lead[f] for f in ("cEmail", "cPhone", "cMobile")}
            title = lead["cFunction"] or lead["cTitle"]
            out["contacts"] = [{**contact, "cName": lead["cContactName"], "cTitle": title, "lPrimary": True}]
        return out

    def win(self, no: int) -> Row:
        """Won by hand (crm.pipeline:close): the first won stage of its team, probability 100, no order
        (iWonOrder 0). Already won or lost: 409 invalid_status."""
        before = self.get(no, lock=True)
        if before["cStatus"] != "open":
            raise AppError("invalid_status", "cStatus", status=409, detail=before["cStatus"])
        after = copy.deepcopy(before)
        self._win(after, 0)
        return self.view(self._save(before, after))

    def _win(self, row: Row, order_id: int) -> None:
        now = clock.utcnow()
        if row["cType"] == "lead":
            row["cType"] = "opportunity"
            row["dConverted"] = now
        stage = self.stages.first(row["cTeam"], won=True)
        if stage is not None:
            self._enter_stage(row, stage, now)
        if row["cStatus"] != "won":
            self._close(row, "won", now)
        row["lActive"] = True
        row["cLostReason"] = ""
        row["iWonOrder"] = order_id

    def mark_won(self, no: int, order_id: int) -> str:
        """An order confirmed from the opportunity `no` (the quotes / orders wave, 0041 §2.5): locks the lead; when it
        is already won it changes nothing and returns "already_won" (an opportunity is won once, whatever the number
        of orders); else it is won by that order (iWonOrder; a lost one too: the order is the evidence) and returns
        "won". 404 not_found when there is no such lead (not the caller's record scope: the order is the evidence)."""
        before = self._find(no, lock=True)
        if before["cStatus"] == "won":
            return "already_won"
        after = copy.deepcopy(before)
        self._win(after, int(order_id))
        self._save(before, after)
        return "won"

    def lose(self, no: int, reason: str, note: str = "") -> Row:
        """Lost with a reason (always required, 0041 §2.1: 422 required/cLostReason; an active lost reason, else
        unknown_ref): archived (lActive false), probability 0, the reason and the note kept. Not open: 409."""
        before = self.get(no, lock=True)  # 404 first
        if not text(reason):
            raise AppError("required", "cLostReason")
        found = self.masters["lost_reasons"].active(reason, "cLostReason")
        if before["cStatus"] != "open":
            raise AppError("invalid_status", "cStatus", status=409, detail=before["cStatus"])
        after = copy.deepcopy(before)
        self._close(after, "lost", clock.utcnow())
        after["cLostReason"] = found["cCode"]
        after["cCloseNote"] = text(note)
        return self.view(self._save(before, after))

    def restore(self, no: int) -> Row:
        """Back to open and active (a lost one, or one won by hand: it leaves the won stage for the first stage of
        its team). One won by an order stays won (409 invalid_status, detail won_by_order); an open one: 409."""
        before = self.get(no, lock=True)
        if before["cStatus"] == "open":
            raise AppError("invalid_status", "cStatus", status=409, detail="open")
        if before["iWonOrder"]:
            raise AppError("invalid_status", "cStatus", status=409, detail="won_by_order")
        after = copy.deepcopy(before)
        self._reopen(after)
        if after["cType"] == "opportunity" and before["cStatus"] == "won":
            current = self.stages.find(after["cStage"]) if after["cStage"] else None
            if current is None or current.get("lWon"):
                self._enter_stage(after, self.stages.first(after["cTeam"]), clock.utcnow())
        return self.view(self._save(before, after))

    # ------------------------------------------------------------ the chatter, the activities
    def lead_id(self, no: int) -> int:
        return int(self.get(no)["id"])

    def timeline(self, no: int, args: Mapping[str, str]) -> dict[str, Any]:
        return self.records_timeline(self.lead_id(no), args)

    def records_timeline(self, lead_id: int, args: Mapping[str, str]) -> dict[str, Any]:
        return self.records.timeline(MODEL, lead_id, self.activities, text(args.get("before")), limit_in(args))

    def note(self, no: int, payload: Mapping[str, Any]) -> Row:
        lead_id = int(self.get(no, lock=True)["id"])  # locked: a delete at the same time leaves no orphan note
        check_length(text(payload.get("cBody")), "cBody", MAX_NOTE)
        return self.records.note(MODEL, lead_id, text(payload.get("cBody")), text(payload.get("cSubject")))

    def lead_activities(self, no: int) -> list[Row]:
        return self.activities.of_record(MODEL, self.lead_id(no))

    def plan_activity(self, no: int, payload: Mapping[str, Any]) -> Row:
        """A follow-up of the lead (its assignee, due date, reminder). The lead is locked, as by note()."""
        row = self.get(no, lock=True)
        return self.activities.create(MODEL, int(row["id"]), payload)

    def activity_done(self, lead_id: int) -> None:
        """An activity of the lead was done: its dLastActivity (and its score, the recency rule)."""
        changes: Row = {"dLastActivity": clock.utcnow()}
        row = self.repo.by_ids([lead_id]).get(lead_id)
        if row is not None and self.scorer is not None:
            score = self.scorer({**row, **changes})
            if score is not None:
                changes["score"] = score
        self.repo.update(lead_id, changes)

    def labels(self, ids: list[int]) -> dict[int, Row]:
        return {
            i: {"iNo": r["iNo"], "cName": r["cName"], "cType": r["cType"]} for i, r in self.repo.by_ids(ids).items()
        }

    # ------------------------------------------------------------ the quotes wave (hook)
    def for_quote(self, no: int) -> Row:
        """What a quotation made from the opportunity takes (0039 §6 POST .../quotation, the quotes wave of 0041): an
        open opportunity with a customer. 409 invalid_status otherwise, 422 required/cCustomer. Nothing is written:
        the quotes service creates the quote with iOpportunity = no and calls mark_won when its order is confirmed."""
        row = self.get(no)
        if row["cType"] != "opportunity" or row["cStatus"] != "open":
            raise AppError("invalid_status", "cStatus", status=409, detail=f"{row['cType']}/{row['cStatus']}")
        if not row["cCustomer"]:
            raise AppError("required", "cCustomer")
        keys = ("iNo", "cCustomer", "cContactUid", "cTeam", "cSalesperson", "cCurrency", "cLang", "branchId")
        return {k: row[k] for k in keys}

    # ------------------------------------------------------------ the kanban and the won report
    def pipeline(self, team: str, salesperson: str) -> dict[str, Any]:
        """The stages of the team (folded flag, won flag) with their open opportunities (light cards), the count and
        the expected and weighted revenue per currency of each stage. Every open opportunity is in one column (0045
        C6): an inactive stage that still has some is there (lActive false), and a last column with no code holds those
        without a usable stage. Each card has its next activity (0046 D3)."""
        cards = self._with_next(self._with_duplicates(self.repo.board(team, salesperson, scope=self.record_scope())))
        places = self._places(c["cCurrency"] for c in cards)
        by_stage: dict[str, list[Row]] = {}
        for c in cards:
            by_stage.setdefault(c["cStage"].lower(), []).append(c)
        out = []
        for st, codes in self._columns(team, by_stage):
            mine = by_stage.get(codes[0], []) if len(codes) == 1 else [c for c in cards if c["cStage"].lower() in codes]
            sums = [
                (c["cCurrency"], rev, rev * Decimal(c["dProbability"] or 0) / 100)
                for c in mine
                for rev in [Decimal(c["dExpectedRevenue"] or 0)]
            ]
            out.append(
                {
                    **self._stage_head(st),
                    "lFold": st["lFold"],
                    "count": len(mine),
                    "totals": self._totals(sums, places),
                    "cards": [self.card(c) for c in mine],
                }
            )
        return {"team": team, "salesperson": salesperson, "stages": out}

    def _columns(self, team: str, used: Iterable[str]) -> list[tuple[Row, list[str]]]:
        """The columns of the kanban and the funnel, in order: [(stage, the lower-case codes it holds)]. used: the
        codes that have cards. An inactive stage is there only when used; NO_STAGE, last, holds the codes left.
        iPos: the place of the stage among all those of the company, whatever is left out here (its color on the
        screens); for NO_STAGE, how many there are."""
        left = dict.fromkeys(used)
        out: list[tuple[Row, list[str]]] = []
        stages = self.stages.repo.all(lines=False)
        for pos, st in enumerate(stages):
            if team and st["cTeam"] and not _same(st["cTeam"], team):
                continue
            code = st["cCode"].lower()
            if st.get("lActive") or code in left:
                out.append(({**st, "iPos": pos}, [code]))
                left.pop(code, None)
        return [*out, ({**NO_STAGE, "iPos": len(stages)}, list(left))] if left else out

    @staticmethod
    def _stage_head(st: Row) -> Row:
        return {
            **{k: st[k] for k in ("cCode", "cDescFR", "cDescEN", "lWon", "iPos")},
            "lActive": bool(st.get("lActive")),
        }

    @staticmethod
    def _totals(sums: Iterable[tuple[str, Decimal, Decimal]], places: Mapping[str, int]) -> list[Row]:
        """The (currency, expected, weighted) amounts summed per currency, each sum rounded once (0045 C7)."""
        totals: dict[str, list[Decimal]] = {}
        for cur, revenue, weighted in sums:
            t = totals.setdefault(cur, [Decimal(0), Decimal(0)])
            t[0] += revenue
            t[1] += weighted
        return [
            {"cCurrency": cur, "dRevenue": _money(v[0], places[cur]), "dWeighted": _money(v[1], places[cur])}
            for cur, v in sorted(totals.items())
        ]

    def funnel(self, team: str = "", salesperson: str = "") -> dict[str, Any]:
        """The open opportunities per stage (the columns of the kanban, in the same order) and all together, summed by
        the database: {"count", "totals", "stages": [{cCode, cDescFR, cDescEN, lWon, iPos, lActive, count,
        totals}]}."""
        rows = self.repo.funnel(team, salesperson, scope=self.record_scope())
        places = self._places(r["currency"] for r in rows)
        by_stage: dict[str, list[Row]] = {}
        for r in rows:
            by_stage.setdefault(r["stage"].lower(), []).append(r)

        def figures(mine: list[Row]) -> Row:
            sums = ((r["currency"], r["revenue"], r["weighted"]) for r in mine)
            return {"count": sum(r["n"] for r in mine), "totals": self._totals(sums, places)}

        return {
            **figures(rows),
            "stages": [
                {**self._stage_head(st), **figures([r for code in codes for r in by_stage.get(code, [])])}
                for st, codes in self._columns(team, by_stage)
            ],
        }

    def won_report(self, args: Mapping[str, str]) -> dict[str, Any]:
        """The leads won between ?from= and ?to= (business days, both included), per currency: each lead counted
        once (won by hand or by its first order), its expected revenue."""
        _first, _last, start, end = period_in(args)
        rows = self.repo.won(start, end, text(args.get("team")), text(args.get("salesperson")), self.record_scope())
        places = self._places(r["currency"] for r in rows)
        return {
            "count": sum(int(r["n"]) for r in rows),
            "byCurrency": [
                {
                    "cCurrency": r["currency"],
                    "count": int(r["n"]),
                    "byOrder": int(r["by_order"]),
                    "dRevenue": _money(Decimal(r["revenue"]), places[r["currency"]]),
                }
                for r in rows
            ],
        }

    def _places(self, currencies: Iterable[str]) -> dict[str, int]:
        """{currency: its decimals}, each currency read once for all the totals of a call."""
        return {cur: int(self.refs["decimals"](cur)) for cur in set(currencies)}

    # ------------------------------------------------------------ demo data life cycle
    def clear(self) -> None:
        ids = self.repo.ids()
        self.records.forget(MODEL, ids)
        self.activities.forget(MODEL, ids)
        self.repo.clear()
