"""Lead scoring (docs/decisions/0039 §2.8 as built in wave W2, task C; feature crm.advanced): rules the company
writes, a score 0-100 stored on the lead (`crm_leads.score`, `score` in the lead's payload), recomputed whenever the
lead is saved (created, changed, assigned, an activity done) and on demand for every open lead (recompute()).

A rule (settings "scoring": {"rules": [...]}), each adding its points (-100..100) when it matches:
    {"cKind": "source",   "cValue": "web",       "iPoints": 20}   cSource is one of the codes (comma separated)
    {"cKind": "territory","cValue": "QC,ON",     "iPoints": 10}   cProvince is one of them
    {"cKind": "value",    "dMin": "10000",       "iPoints": 25}   dExpectedRevenue >= dMin
    {"cKind": "recency",  "iDays": 7,            "iPoints": 20}   the last activity (else the creation) within iDays
    {"cKind": "field",    "cField": "cEmail",    "iPoints": 5}    the field is filled in (FIELDS)
The score is the sum, kept between 0 and 100. No rule, or the plan has no crm.advanced: the score is left as it is
(0 for a new lead). The naive Bayes of 0039 §2.8 (frequencies, automatic probability) stays for later: this score
does not change dProbability.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from powererp.core import clock
from powererp.core.errors import AppError
from powererp.core.values import text

from .automation_repository import AutomationRepository

Row = dict[str, Any]
KINDS = ("source", "territory", "value", "recency", "field")
# the lead fields a "field" rule may check (filled in = not empty)
FIELDS = (
    "cEmail",
    "cPhone",
    "cMobile",
    "cPartnerName",
    "cContactName",
    "cWebsite",
    "cCity",
    "cProvince",
    "cFunction",
    "cNotes",
    "dExpectedRevenue",
    "dExpectedClose",
)
MAX_RULES = 50
MAX_POINTS = 100
BATCH = 500
# the rules the setup screen proposes ("Use the suggested rules")
SUGGESTED = [
    {"cKind": "field", "cField": "cEmail", "iPoints": 10},
    {"cKind": "field", "cField": "cPhone", "iPoints": 10},
    {"cKind": "field", "cField": "cPartnerName", "iPoints": 10},
    {"cKind": "value", "dMin": "10000", "iPoints": 25},
    {"cKind": "recency", "iDays": 7, "iPoints": 25},
    {"cKind": "source", "cValue": "web", "iPoints": 20},
]


def _codes(value: Any) -> list[str]:
    return [c.strip() for c in text(value).split(",") if c.strip()]


def _int(value: Any, field: str, low: int, high: int) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise AppError("invalid_value", field) from None
    if not low <= n <= high:
        raise AppError("out_of_range", field, detail=f"{low}..{high}")
    return n


def _decimal(value: Any, field: str) -> Decimal:
    try:
        d = Decimal(text(value) or "x")
    except InvalidOperation:
        raise AppError("invalid_value", field) from None
    if not d.is_finite() or d < 0:
        raise AppError("invalid_value", field)
    return d


def clean_rules(raw: Any) -> list[Row]:
    """The rules sent by the setup screen, checked: 422 invalid_body/rules (not a list), invalid_choice/cKind,
    required/cValue, invalid_choice/cField, invalid_value / out_of_range (iPoints, iDays, dMin)."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise AppError("invalid_body", "rules")
    if len(raw) > MAX_RULES:
        raise AppError("out_of_range", "rules", detail=f"0..{MAX_RULES}")
    out = []
    for r in raw:
        if not isinstance(r, Mapping):
            raise AppError("invalid_body", "rules")
        kind = text(r.get("cKind"))
        if kind not in KINDS:
            raise AppError("invalid_choice", "cKind", detail=kind)
        rule: Row = {"cKind": kind, "iPoints": _int(r.get("iPoints"), "iPoints", -MAX_POINTS, MAX_POINTS)}
        if kind in ("source", "territory"):
            codes = _codes(r.get("cValue"))
            if not codes:
                raise AppError("required", "cValue")
            rule["cValue"] = ",".join(codes)
        elif kind == "value":
            rule["dMin"] = format(_decimal(r.get("dMin"), "dMin"), "f")
        elif kind == "recency":
            rule["iDays"] = _int(r.get("iDays"), "iDays", 1, 3650)
        else:
            field = text(r.get("cField"))
            if field not in FIELDS:
                raise AppError("invalid_choice", "cField", detail=field)
            rule["cField"] = field
        out.append(rule)
    return out


def score_of(lead: Mapping[str, Any], rules: list[Row], now: datetime) -> int:
    """The score of a lead (its API row) under these rules, 0..100."""
    total = 0
    for r in rules:
        kind = r["cKind"]
        hit = False
        if kind in ("source", "territory"):
            value = text(lead.get("cSource" if kind == "source" else "cProvince")).strip().lower()
            hit = bool(value) and value in {c.lower() for c in _codes(r.get("cValue"))}
        elif kind == "value":
            try:
                hit = Decimal(text(lead.get("dExpectedRevenue")) or "-1") >= Decimal(text(r.get("dMin")) or "0")
            except InvalidOperation:
                hit = False
        elif kind == "recency":
            last = lead.get("dLastActivity") or lead.get("dCreated")
            at = _when(last)
            hit = at is not None and now - at <= timedelta(days=int(r.get("iDays") or 0))
        elif kind == "field":
            hit = bool(text(lead.get(r.get("cField") or "")).strip())
        if hit:
            total += int(r.get("iPoints") or 0)
    return max(0, min(100, total))


def _when(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    v = text(value)
    if not v:
        return None
    try:
        return datetime.fromisoformat(v)
    except ValueError:
        return None


class ScoringService:
    def __init__(
        self,
        repo: AutomationRepository,
        allowed: Callable[[], bool],
        open_leads: Callable[[int, int], list[Row]],
        username: Callable[[], str],
    ) -> None:
        """allowed(): the company's plan opens crm.advanced (always in single tenancy); open_leads(after_id, size):
        the open leads (API rows with their id) in id order, for recompute()."""
        self.repo = repo
        self.allowed = allowed
        self.open_leads = open_leads
        self.username = username

    def config(self) -> Row:
        row = self.repo.settings() or {}
        stored = row.get("scoring") or {}
        return {"rules": list(stored.get("rules") or []), "suggested": SUGGESTED}

    def save(self, payload: Mapping[str, Any]) -> Row:
        rules = clean_rules(payload.get("rules"))
        self.repo.settings_for_update()
        self.repo.save_settings(
            {"scoring": {"rules": rules}, "updated_at": clock.utcnow(), "updated_by": self.username()}
        )
        return self.config()

    def rules(self) -> list[Row]:
        """The rules in effect ([] when none or the plan does not open scoring)."""
        if not self.allowed():
            return []
        return list(((self.repo.settings() or {}).get("scoring") or {}).get("rules") or [])

    def score(self, lead: Mapping[str, Any]) -> int | None:
        """The score of a lead being saved, None when scoring is off (the stored score stays)."""
        rules = self.rules()
        return score_of(lead, rules, clock.utcnow()) if rules else None

    def recompute(self) -> Row:
        """Every open lead scored again (the recency rule moves with time): {"updated": n leads whose score changed,
        "scored": n leads read}."""
        rules = self.rules()
        if not rules:
            return {"updated": 0, "scored": 0}
        now = clock.utcnow()
        after, updated, scored = 0, 0, 0
        while True:
            rows = self.open_leads(after, BATCH)
            if not rows:
                break
            changes = {}
            for r in rows:
                s = score_of(r, rules, now)
                if s != int(r.get("score") or 0):
                    changes[int(r["id"])] = s
            self.repo.set_scores(changes)
            updated += len(changes)
            scored += len(rows)
            after = int(rows[-1]["id"])
        return {"updated": updated, "scored": scored}
