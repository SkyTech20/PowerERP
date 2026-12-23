"""The onboarding of a new company (docs/decisions/0040 §10): the steps the owner goes through after the sign-up, kept on
the company (companies.onboarding_step and the answers), so the wizard resumes at the last step.

Steps, in order: company (name, country fixed CA, province, time zone, currency, language) -> needs (industry, staff
range, needs, first objective: the plan recommendation reads them) -> plan (continue Free, start the trial, subscribe
or contact sales: nothing is bought here; "trial" starts the Business trial of the company at once, the same as Start
trial on My plan, the owner only: 403 forbidden/owner for another administrator) -> first_session (a clean workspace, or the demo
data loaded in this new company) -> maestro (the Maestro introduction) -> done.

A step may be saved again (going back) once reached; a step not reached yet answers 409 step_not_reached (detail: the
current step). Saving a step moves the company to the step after it, never back. Once the wizard is done, every save
answers 409 invalid_status (detail "done"): the companies made before the sign-up (and by the operator) are at "done",
and a save there would load the demo over real data or change the company's settings around the master screens. After
the demo first session, the company step (time zone, currency) is closed too (409 invalid_status, detail
"first_session"): the demo rows were made for them. Outside the online service nothing is saved (404).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Protocol

from powererp.core.errors import AppError
from powererp.core.values import text

from .recommend import INDUSTRIES, NEEDS, STAFF_RANGES, recommend

Row = dict[str, Any]
STEPS = ("company", "needs", "plan", "first_session", "maestro")
DONE = "done"
LANGS = ("fr", "en")
CURRENCIES = ("CAD", "USD")
PROVINCES = ("QC", "ON", "NB", "NS", "PE", "NL", "MB", "SK", "AB", "BC", "YT", "NT", "NU")
TIMEZONES = (
    "America/St_Johns",
    "America/Halifax",
    "America/Glace_Bay",
    "America/Moncton",
    "America/Goose_Bay",
    "America/Toronto",
    "America/Iqaluit",
    "America/Winnipeg",
    "America/Rankin_Inlet",
    "America/Regina",
    "America/Swift_Current",
    "America/Edmonton",
    "America/Cambridge_Bay",
    "America/Yellowknife",
    "America/Inuvik",
    "America/Vancouver",
    "America/Whitehorse",
    "America/Dawson",
)
PLAN_CHOICES = ("free", "trial", "subscribe", "contact")
FIRST_SESSIONS = ("clean", "demo")
MAX_NAME = 200


class OnboardingRepo(Protocol):
    def company(self, company_id: int, lock: bool = False) -> Row | None: ...
    def save_company(self, company_id: int, values: Row) -> None: ...
    def set_demo(self, account_id: int) -> None: ...


def _choice(p: Row, field: str, choices: tuple[str, ...], default: str | None = None) -> str:
    value = text(p.get(field)).strip()
    if not value:
        if default is not None:
            return default
        raise AppError("required", field)
    if value not in choices:
        raise AppError("invalid_choice", field)
    return value


class OnboardingService:
    def __init__(
        self,
        repo: OnboardingRepo,
        company_id: Callable[[], int],
        load_demo: Callable[[], None],
        forget: Callable[[], None] = lambda: None,
        online: Callable[[], bool] = lambda: True,
        start_trial: Callable[[], None] = lambda: None,
    ) -> None:
        """company_id(): the company of the request (the wizard works on it); load_demo(): the demo data loaded in
        that company; forget(): the cached time zone of the tenant is read again (a new time zone); online(): the
        online service (config.is_saas): the wizard is saved there only; start_trial(): the Business trial of the
        company starts (the trial service, as POST /api/account/trial: 403 forbidden/owner, 409 trial_used...)."""
        self.repo = repo
        self.company_id = company_id
        self.load_demo = load_demo
        self.forget = forget
        self.online = online
        self.start_trial = start_trial

    def _company(self, lock: bool = False) -> Row:
        row = self.repo.company(self.company_id(), lock)
        if row is None:
            raise AppError("not_found", status=404)
        return row

    @staticmethod
    def pending_step(row: Row | None) -> str | None:
        """The step the wizard opens on, None when it is done (or there is no company)."""
        step = row.get("onboarding_step") if row else None
        return None if step in (None, DONE) else str(step)

    @staticmethod
    def _view(row: Row) -> Row:
        needs = [n for n in (row.get("needs") or []) if n in NEEDS]
        step = str(row.get("onboarding_step") or DONE)
        return {
            "step": step,
            "steps": list(STEPS),
            "done": step == DONE,
            "company": {
                "name": row["name"],
                "country": row.get("country") or "CA",
                "province": row.get("province") or "",
                "timezone": row.get("timezone") or "",
                "currency": row.get("currency") or "CAD",
                "lang": row.get("lang") or "fr",
                "industry": row.get("industry") or "",
                "staffRange": row.get("staff_range") or "",
                "needs": needs,
                "firstObjective": row.get("first_objective") or "",
            },
            "firstSession": row.get("first_session") or "",
            "recommendation": recommend(needs, str(row.get("staff_range") or "1")) if needs else None,
            "choices": {
                "provinces": list(PROVINCES),
                "timezones": list(TIMEZONES),
                "currencies": list(CURRENCIES),
                "langs": list(LANGS),
                "industries": list(INDUSTRIES),
                "staffRanges": list(STAFF_RANGES),
                "needs": list(NEEDS),
                "plans": list(PLAN_CHOICES),
                "firstSessions": list(FIRST_SESSIONS),
            },
        }

    def state(self) -> Row:
        """GET /api/account/onboarding: the step, the answers so far, the recommendation once the needs are known."""
        return self._view(self._company())

    def save(self, step: str, p: Row) -> Row:
        """PUT /api/account/onboarding/<step>: the answers of one step; the company moves on to the next step. 404
        step unknown or not the online service; 409 step_not_reached (detail: the current step), invalid_status (the
        wizard is done, detail "done"; the company step after the demo, detail "first_session"), already_chosen/choice
        (the first session is chosen once; detail: the choice made), demo_needs_empty_company (the demo goes only into a
        company with no business data, decision 0044); 422 required / invalid_choice / invalid_value; the plan step
        with "trial": the errors of the trial (403 forbidden/owner, 409 not_free, trial_unavailable)."""
        if step not in STEPS or not self.online():
            raise AppError("not_found", status=404)
        row = self._company(lock=True)
        current = str(row.get("onboarding_step") or DONE)
        if current not in STEPS:  # done: the wizard is closed for good (and every company made before the sign-up)
            raise AppError("invalid_status", status=409, detail=DONE)
        at = STEPS.index(current)
        index = STEPS.index(step)
        if step == "company" and row.get("first_session") == "demo":
            raise AppError("invalid_status", status=409, detail="first_session")
        if index > at:
            raise AppError("step_not_reached", "step", 409, detail=current)
        handlers = {
            "company": self._company_step,
            "needs": self._needs_step,
            "plan": self._plan_step,
            "first_session": self._first_session_step,
            "maestro": self._maestro_step,
        }
        values = handlers[step](p, row)
        nxt = STEPS.index(step) + 1
        if nxt > at:
            values["onboarding_step"] = STEPS[nxt] if nxt < len(STEPS) else DONE
        self.repo.save_company(int(row["id"]), values)
        return self._view({**row, **values})

    # ---------------------------------------------------------------- the steps
    def _company_step(self, p: Row, row: Row) -> Row:
        name = text(p.get("name")).strip()
        if not name:
            raise AppError("required", "name")
        if len(name) > MAX_NAME:
            raise AppError("invalid_value", "name")
        country = text(p.get("country")).strip().upper() or "CA"
        if country != "CA":
            raise AppError("invalid_choice", "country")  # Canada only (decision 0040)
        values = {
            "name": name,
            "province": _choice(p, "province", PROVINCES),
            "timezone": _choice(p, "timezone", TIMEZONES),
            "currency": _choice(p, "currency", CURRENCIES, "CAD"),
            "lang": _choice(p, "lang", LANGS, str(row.get("lang") or "fr")),
        }
        if values["timezone"] != row.get("timezone"):
            self.forget()
        return values

    def _needs_step(self, p: Row, _row: Row) -> Row:
        needs = p.get("needs")
        if not isinstance(needs, list) or not needs:
            raise AppError("required", "needs")
        if any(not isinstance(n, str) or n not in NEEDS for n in needs):
            raise AppError("invalid_choice", "needs")
        needs = list(dict.fromkeys(needs))
        objective = text(p.get("firstObjective")).strip()
        if objective and objective not in needs:
            raise AppError("invalid_choice", "firstObjective")
        return {
            "industry": _choice(p, "industry", INDUSTRIES),
            "staff_range": _choice(p, "staffRange", tuple(STAFF_RANGES)),
            "needs": needs,
            "first_objective": objective or needs[0],
        }

    def _plan_step(self, p: Row, _row: Row) -> Row:
        """The choice is kept nowhere: "trial" starts the trial now; subscribe / contact are done on My plan."""
        if _choice(p, "choice", PLAN_CHOICES) == "trial":
            try:
                self.start_trial()
            except AppError as e:
                if e.code != "trial_used":  # the step saved again (going back): the trial runs already
                    raise
        return {}

    def _first_session_step(self, p: Row, row: Row) -> Row:
        choice = _choice(p, "choice", FIRST_SESSIONS)
        made = row.get("first_session") or ""
        if made:
            if made != choice:
                raise AppError("already_chosen", "choice", 409, detail=made)
            return {}
        if choice == "demo":
            self.load_demo()  # first: 409 demo_needs_empty_company when the company already holds business data
            self.repo.set_demo(int(row["account_id"]))
        return {"first_session": choice}

    def _maestro_step(self, _p: Row, _row: Row) -> Row:
        return {}


__all__ = [
    "CURRENCIES",
    "DONE",
    "FIRST_SESSIONS",
    "PLAN_CHOICES",
    "STEPS",
    "TIMEZONES",
    "OnboardingRepo",
    "OnboardingService",
]
