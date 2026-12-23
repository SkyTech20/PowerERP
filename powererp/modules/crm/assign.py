"""Assignment of the leads (docs/decisions/0039 §2.7 as built in wave W2, task C; feature crm.advanced).

Settings ("assignment" of crm_settings, the CRM setup screen):
    {"lEnabled": true, "cDefaultTeam": "DIRECT", "lNotify": true,
     "rules": [{"cKind": "territory", "cValue": "QC,NB", "cTeam": "EST", "cUser": ""},
               {"cKind": "source", "cValue": "web", "cTeam": "", "cUser": "julie"}]}
A new lead with no salesperson (any channel: the screens, the API, the web form, an import), and "Assign now" for the
open unassigned leads, go through choose():
  1. the rules in their order, the first that matches: territory = cProvince is one of cValue (comma separated),
     source = cSource is one of them. Its user (cUser) gets the lead; else its team does.
  2. no rule matched: the lead's own team, else cDefaultTeam.
  3. a team gets a member by round robin: its active, not paused members in alphabetical order, the one after the
     member who got the previous lead (crm_assign_cursors, its row locked: fair when leads arrive at the same time),
     skipping a member whose iCapacity (> 0) of leads assigned in the last 30 days is used up (0 = no cap). Only the
     teams with lAssignEnabled share their leads this way; another team keeps the lead unassigned.
Each assignment is a change of cSalesperson / cTeam through LeadService.update (written on the chatter), plus a
"system" message saying why; with lNotify the assignee gets an activity due today with a reminder now (the reminder
job sends the in-app notification and the e-mail). override() is the manual reassignment (same trail, "manual").
"""

from __future__ import annotations

import html
from collections.abc import Callable, Mapping
from datetime import timedelta
from typing import Any

from powererp.core import clock
from powererp.core.errors import AppError, NotFound
from powererp.core.values import text

from ..records.service import ActivityService, RecordLog
from .automation_repository import AutomationRepository
from .service import MODEL, LeadService, TeamService

Row = dict[str, Any]
KINDS = ("territory", "source")
MAX_RULES = 100
CAPACITY_DAYS = 30
RUN_LIMIT = 500  # leads assigned by one "Assign now"
TEXTS = {  # the system message and the activity, in the company's / the assignee's language
    "fr": {
        "rule": "Attribuée à {user} par la règle {n} ({kind} : {value}).",
        "team": "Attribuée à {user} par rotation dans l'équipe {team}.",
        "user": "Attribuée à {user}.",
        "manual": "Réattribuée à {user} par {by} (manuel).",
        "kind.territory": "territoire",
        "kind.source": "source",
        "todo": "Nouvelle piste à traiter : {name}",
    },
    "en": {
        "rule": "Assigned to {user} by rule {n} ({kind}: {value}).",
        "team": "Assigned to {user} by rotation in team {team}.",
        "user": "Assigned to {user}.",
        "manual": "Reassigned to {user} by {by} (manual).",
        "kind.territory": "territory",
        "kind.source": "source",
        "todo": "New lead to follow up: {name}",
    },
}


def _codes(value: Any) -> list[str]:
    return [c.strip() for c in text(value).split(",") if c.strip()]


def _lang(value: str) -> str:
    return value if value in TEXTS else "fr"


class AssignmentService:
    def __init__(
        self,
        repo: AutomationRepository,
        leads: LeadService,
        teams: TeamService,
        records: RecordLog,
        activities: ActivityService,
        user_exists: Callable[[str], bool],
        allowed: Callable[[], bool],
        username: Callable[[], str],
    ) -> None:
        """allowed(): the company's plan opens crm.advanced (always in single tenancy)."""
        self.repo = repo
        self.leads = leads
        self.teams = teams
        self.records = records
        self.activities = activities
        self.user_exists = user_exists
        self.allowed = allowed
        self.username = username

    # ------------------------------------------------------------ settings
    def config(self) -> Row:
        stored = (self.repo.settings() or {}).get("assignment") or {}
        return {
            "lEnabled": bool(stored.get("lEnabled")),
            "cDefaultTeam": text(stored.get("cDefaultTeam")),
            "lNotify": bool(stored.get("lNotify", True)),
            "rules": list(stored.get("rules") or []),
        }

    def save(self, payload: Mapping[str, Any]) -> Row:
        """Check and keep the settings: 422 unknown_ref/cDefaultTeam, invalid_body/rules, invalid_choice/cKind,
        required/cValue, required/cTeam (a rule names a team or a user), unknown_ref/cTeam, unknown_ref/cUser."""
        default_team = text(payload.get("cDefaultTeam")).strip()
        if default_team:
            default_team = self.teams.active(default_team, "cDefaultTeam")["cCode"]
        raw = payload.get("rules")
        if raw is not None and not isinstance(raw, list):
            raise AppError("invalid_body", "rules")
        if len(raw or []) > MAX_RULES:
            raise AppError("out_of_range", "rules", detail=f"0..{MAX_RULES}")
        rules = []
        for r in raw or []:
            if not isinstance(r, Mapping):
                raise AppError("invalid_body", "rules")
            kind = text(r.get("cKind"))
            if kind not in KINDS:
                raise AppError("invalid_choice", "cKind", detail=kind)
            codes = _codes(r.get("cValue"))
            if not codes:
                raise AppError("required", "cValue")
            team, user = text(r.get("cTeam")).strip(), text(r.get("cUser")).strip()
            if not team and not user:
                raise AppError("required", "cTeam")
            if team:
                team = self.teams.active(team, "cTeam")["cCode"]
            if user and not self.user_exists(user):
                raise AppError("unknown_ref", "cUser", detail=user)
            rules.append({"cKind": kind, "cValue": ",".join(codes), "cTeam": team, "cUser": user})
        value = {
            "lEnabled": bool(payload.get("lEnabled")),
            "cDefaultTeam": default_team,
            "lNotify": bool(payload.get("lNotify", True)),
            "rules": rules,
        }
        self.repo.settings_for_update()
        self.repo.save_settings({"assignment": value, "updated_at": clock.utcnow(), "updated_by": self.username()})
        return self.config()

    # ------------------------------------------------------------ choosing
    def choose(self, lead: Mapping[str, Any], cfg: Mapping[str, Any]) -> tuple[str, str, Row] | None:
        """(team, user, why) for an unassigned lead, or None when nobody can take it. `why`: the reason of the
        system message ({"key": "rule" | "team" | "user", ...}). Locks the round robin row of the team it uses."""
        team = text(lead.get("cTeam"))
        for n, rule in enumerate(cfg.get("rules") or [], 1):
            field = "cProvince" if rule["cKind"] == "territory" else "cSource"
            value = text(lead.get(field)).strip().lower()
            if not value or value not in {c.lower() for c in _codes(rule.get("cValue"))}:
                continue
            why = {"key": "rule", "n": n, "kind": rule["cKind"], "value": rule["cValue"]}
            if rule.get("cUser") and self.user_exists(rule["cUser"]):
                return (rule.get("cTeam") or team), rule["cUser"], why
            team = rule.get("cTeam") or team
            user = self._round_robin(team)
            return (team, user, why) if user else None
        team = team or text(cfg.get("cDefaultTeam"))
        user = self._round_robin(team)
        return (team, user, {"key": "team", "team": team}) if user else None

    def _round_robin(self, team_code: str) -> str:
        """The next member of the team (see the module's text), "" when none can take a lead."""
        if not team_code:
            return ""
        team = self.teams.find(team_code)
        if team is None or not team.get("lActive") or not team.get("lAssignEnabled"):
            return ""
        members = sorted(
            (m for m in team.get("members", []) if m.get("lActive", True) and not m.get("lPaused")),
            key=lambda m: text(m.get("cUser")).lower(),
        )
        if not members:
            return ""
        key = text(team["cCode"]).lower()[:40]
        last = self.repo.cursor_for_update(key).lower()  # locked first: the counts below are then current
        capped = [m for m in members if int(m.get("iCapacity") or 0) > 0]
        counts = (
            self.repo.assigned_since((m["cUser"] for m in capped), clock.utcnow() - timedelta(days=CAPACITY_DAYS))
            if capped
            else {}
        )
        eligible = [
            m
            for m in members
            if int(m.get("iCapacity") or 0) <= 0 or counts.get(m["cUser"].lower(), 0) < int(m["iCapacity"])
        ]
        if not eligible:
            return ""
        nxt = next((m for m in eligible if m["cUser"].lower() > last), eligible[0])
        self.repo.set_cursor(key, nxt["cUser"], clock.utcnow())
        return str(nxt["cUser"])

    # ------------------------------------------------------------ assigning
    def on_created(self, lead: Row) -> None:
        """The hook of LeadService.create: a new open lead with no salesperson goes through the rules."""
        if lead.get("cSalesperson") or lead.get("cStatus") != "open" or not self.allowed():
            return
        cfg = self.config()
        if cfg["lEnabled"]:
            self._assign(lead, cfg)

    def _assign(self, lead: Row, cfg: Mapping[str, Any]) -> bool:
        chosen = self.choose(lead, cfg)
        if chosen is None:
            return False
        team, user, why = chosen
        changes: Row = {"cSalesperson": user}
        if team and team.lower() != text(lead.get("cTeam")).lower():
            changes["cTeam"] = team
        self.leads.update(int(lead["iNo"]), changes)
        self._trail(lead, user, why, bool(cfg.get("lNotify", True)))
        return True

    def run(self, team: str = "") -> Row:
        """ "Assign now": the open, active, unassigned leads (oldest first, at most RUN_LIMIT; one team or all) through
        the rules: {"assigned": n, "left": n not assigned}. 409 invalid_status/lEnabled when the rules are off."""
        cfg = self.config()
        if not cfg["lEnabled"]:
            raise AppError("invalid_status", "lEnabled", status=409, detail="disabled")
        assigned = left = 0
        for no in self.repo.unassigned(text(team), RUN_LIMIT):
            lead = self.leads.get(no, lock=True)
            if lead.get("cSalesperson") or lead.get("cStatus") != "open":
                continue
            if self._assign(lead, cfg):
                assigned += 1
            else:
                left += 1
        return {"assigned": assigned, "left": left}

    def override(self, no: int, payload: Mapping[str, Any], allows: Callable[[Row], bool]) -> Row:
        """Manual reassignment: cSalesperson (required, an existing user) and optionally cTeam. The lead must be
        open (409 invalid_status) and inside the caller's record scope (`allows`, else 404). Written on the chatter
        with who did it; the new assignee is notified as by the rules."""
        user = text(payload.get("cSalesperson")).strip()
        if not user:
            raise AppError("required", "cSalesperson")
        lead = self.leads.get(no, lock=True)
        if not allows(lead):
            raise NotFound()
        if lead["cStatus"] != "open":
            raise AppError("invalid_status", "cStatus", status=409, detail=lead["cStatus"])
        if not self.user_exists(user):
            raise AppError("unknown_ref", "cSalesperson")
        changes: Row = {"cSalesperson": user}
        if "cTeam" in payload:
            changes["cTeam"] = text(payload.get("cTeam")).strip()
        out = self.leads.update(no, changes)
        if user.lower() != text(lead.get("cSalesperson")).lower():
            self._trail(lead, user, {"key": "manual", "by": self.username()}, bool(self.config().get("lNotify", True)))
        return out

    def _trail(self, lead: Mapping[str, Any], user: str, why: Mapping[str, Any], notify: bool) -> None:
        texts = TEXTS[_lang(self.repo.company_lang())]
        values = {**why, "user": user}
        if "kind" in why:
            values["kind"] = texts["kind." + str(why["kind"])]
        message = texts[str(why["key"])].format(**values)
        self.records.log(MODEL, int(lead["id"]), "system", body_html=html.escape(message))
        if notify:
            mine = TEXTS[_lang(self.repo.user_lang(user) or self.repo.company_lang())]
            name = text(lead.get("cName")) or f"#{lead.get('iNo')}"
            self.activities.create(
                MODEL,
                int(lead["id"]),
                {
                    "cAssignedUser": user,
                    "cSummary": mine["todo"].format(name=name)[:200],
                    "dDeadline": clock.today().isoformat(),
                    "dRemindAt": clock.utcnow().isoformat(timespec="seconds"),
                },
            )
