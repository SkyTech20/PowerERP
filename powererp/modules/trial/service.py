"""The Business trial, the seats of a company and the inactivity purge clock (docs/decisions/0040 sections 4, 5, 8).

Trial (section 5):
- started by the account administrator (the owner) of a company on Free, once per company (trial_history.company_id
  UNIQUE: 409 trial_used); not on a paid tier, a running trial nor with an open checkout (409 not_free); no card;
- effect: the Free row ends (event `replaced`), a subscription kind `trial`, status `trialing`, on the trial plan's
  published version (Business), amount 0, for plans.trial_days (30); its `features` snapshot is the version's features
  with the trial terms over them (10 seats, 2 warehouses, agents A1-A6, `trial.ai_runs_total` 30 and no monthly run
  quota); a bucket `ai_runs` / `trial` of 30 runs in total for the trial's days; no pack, no seat or warehouse item.
  The Free buckets of the month are not touched: they are there again after the trial (QA-45);
- notices on days 7 (help), 23 and 28 (reminders), each once (trial_history.notices): a mail to the account
  administrators (core/mail.py, French first) and the in-app banner (GET /api/account/trial: `notice`);
- expiry (the job, on core/clock.py): the trial row `expired`, trial_history outcome `expired`, a new Free row (event
  `free_started`), the seats over the Free limit suspended (the owner always keeps a seat; the most recently active
  members keep the others until the owner chooses).

Seats (section 4): the internal members of a company with an active seat. The owner chooses who keeps a seat
(SeatService.choose, PUT /api/account/seats); a suspended member cannot sign in (auth) nor use the company (tenant),
keeps their data, and is reactivated by SeatService.restore() when the company pays again (task T8 / T9).

Inactivity purge clock (section 8): an account whose members have not signed in for `inactive_purge_days` (365) is
due for the purge; its owner gets a mail `inactive_purge_notice_days` ahead ([30, 7]); any login stops the clock.
accounts.purge_after is set only once the first notice is due (else My plan would always show a date), and cleared
when a login moves the clock back.

The rights of the features (write / read / export) are not decided here: the capability service reads the rows this
service writes (the live tier, the ended trial and its `features`, trial_history) - see readOnlyReason in status().
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Protocol, cast

from powererp.core import clock, platform_settings
from powererp.core.errors import AppError, NotFound
from powererp.core.values import business_tz

from .repository import TrialRepository

logger = logging.getLogger(__name__)
Row = dict[str, Any]

UNLIMITED = -1
# The trial terms over the plan version's features (0040 §5): a value already in the version is replaced
TRIAL_TERMS: dict[str, int | None] = {
    "limit.seats": 10,
    "limit.warehouses": 2,
    "trial.ai_runs_total": 30,
    **{f"agent.A{n}": None for n in range(1, 7)},  # access features: present = included
}
TRIAL_DROPS = ("quota.ai_runs_month",)  # the trial bucket replaces the normal allowance
FREE_DEFAULTS: dict[str, int | None] = {"limit.seats": 1, "limit.warehouses": 1}  # when the Free version lacks them
# notice key, day of the trial, mail template
NOTICES: tuple[tuple[str, int, str], ...] = (
    ("d7", 7, "trial_help"),
    ("d23", 23, "trial_reminder"),
    ("d28", 28, "trial_reminder"),
)
SUSPENDED_BY_TRIAL = "trial_expired"
SUSPENDED_BY_OWNER = "seat_limit"
PRODUCT = "PowerERP"


def iso(value: datetime | None) -> str | None:
    """An instant as ISO 8601 UTC ("2027-01-21T15:04:00Z")."""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def due_notices(started_at: datetime, ends_at: datetime, sent: Iterable[str], now: datetime) -> list[str]:
    """The notices of a running trial due at `now` and not sent yet (none once the trial has ended)."""
    if now >= ends_at:
        return []
    done = set(sent)
    return [key for key, day, _t in NOTICES if key not in done and now >= started_at + timedelta(days=day)]


def owner_only(repo: Any, account_id: int, user_id: int | None) -> None:
    """Starting the trial, choosing the seats and handing the account over are the owner's (decision 0040 §4-§5,
    wave 5 and 6 notes): the account's stored owner (accounts.owner_user_id; else its oldest active administrator),
    signed in as a person. Another administrator: 403 forbidden/owner. There is no billing.manage permission yet;
    when it exists, it opens these too."""
    if user_id is None or user_id != repo.owner_id(account_id):
        raise AppError("forbidden", "owner", status=403)


def keep_order(members: list[Row], owner_id: int | None) -> list[Row]:
    """The members in the order they keep a seat: the owner, then the most recently signed in, then those who never
    signed in (oldest user first)."""

    def key(m: Row) -> tuple[bool, bool, float, int]:
        last = m.get("last_login")
        return (m["user_id"] != owner_id, last is None, -_aware(last).timestamp() if last else 0.0, int(m["user_id"]))

    return sorted(members, key=key)


class Mailer(Protocol):
    def prepare(
        self,
        kind: str,
        to: str | list[str],
        template: str,
        lang: str | None = None,
        values: Any = None,
        account_id: int | None = None,
        company_id: int | None = None,
    ) -> Any: ...

    def send(self, out: Any) -> None: ...


class Notifier:
    """The account mails of this module, to the account administrators, each in its language (sent after the commit
    of a request, at once in a job). No sender: logged, nothing sent (the notice stands in-app)."""

    def __init__(self, repo: TrialRepository, mailer: Mailer | None, public_url: Callable[[], str]) -> None:
        self.repo, self.mailer, self.public_url = repo, mailer, public_url

    def link(self) -> str:
        base = self.public_url().strip().rstrip("/")
        return f"{base}/#/account/plan" if base else ""

    def send(
        self, kind: str, template: str, account_id: int, company_id: int | None, values: Callable[[str], Row]
    ) -> int:
        if self.mailer is None:
            return 0
        sent = 0
        for admin in self.repo.admin_contacts(account_id):
            lang = admin["lang"] if admin["lang"] in ("en", "fr") else "fr"
            try:
                out = self.mailer.prepare(
                    kind,
                    admin["email"],
                    template,
                    lang,
                    {"product": PRODUCT, "link": self.link(), **values(lang)},
                    account_id=account_id,
                    company_id=company_id,
                )
            except AppError as e:  # no platform sender (503), an address refused: logged, the notice stands in-app
                logger.warning("PowerERP: %s of account %s not mailed (%s)", template, account_id, e.code)
                if e.code == "mail_not_configured":
                    return sent
                continue
            self.mailer.send(out)
            sent += 1
        return sent


def day_text(value: datetime | date, lang: str) -> str:
    """A day in the mails: 21 janvier 2027 / January 21, 2027 (the business time zone)."""
    day = value.astimezone(business_tz()).date() if isinstance(value, datetime) else value
    if lang == "en":
        return f"{day:%B} {day.day}, {day.year}"
    months = (
        "janvier",
        "février",
        "mars",
        "avril",
        "mai",
        "juin",
        "juillet",
        "août",
        "septembre",
        "octobre",
        "novembre",
        "décembre",
    )
    return f"{day.day} {months[day.month - 1]} {day.year}"


class SeatService:
    """The seats of a company (0040 §4): who holds one, the limit of the live tier, the owner's choice, the
    suspension after a trial or a downgrade and the restore when the company pays again."""

    def __init__(
        self,
        repo: TrialRepository,
        saas: Callable[[], bool],
        capability_limit: Callable[[int], int | None] | None = None,
    ) -> None:
        """`capability_limit(company_id)`: the seat limit as the capability service answers it (powererp/core/
        capabilities.py; -1 = unlimited, None = the live tier does not set limit.seats: read here)."""
        self.repo, self.saas, self.capability_limit = repo, saas, capability_limit

    # ------------------------------------------------------------ the limit
    def features(self, sub: Row | None) -> dict[str, int | None]:
        """The features of a live tier: its snapshot, else the published version of its plan; Free (also no live
        tier at all) with FREE_DEFAULTS under them."""
        free = self.repo.free_plan()
        if sub is not None and sub.get("features") is not None:
            features = dict(sub["features"])
        elif sub is not None:
            features = self.repo.version_features(
                sub.get("plan_version_id") or self.repo.published_version(int(sub["plan_id"]))
            )
        else:
            features = self.repo.version_features(free["version_id"] if free else None)
        is_free = sub is None or (free is not None and sub["plan_id"] == free["id"])
        return {**FREE_DEFAULTS, **features} if is_free else features

    def limit(self, company_id: int) -> int:
        """The seats of the company's live tier (plan + seat items); -1 = unlimited. Asked to the capability service
        first (one decision of what a company may do, 0040 §7)."""
        if self.capability_limit is not None:
            value = self.capability_limit(company_id)
            if value is not None:
                return value
        return self.limit_of(company_id, self.repo.live_tier(company_id))

    def limit_of(self, company_id: int, sub: Row | None) -> int:
        value = self.features(sub).get("limit.seats")
        if value is None or int(value) == UNLIMITED:
            return UNLIMITED
        extra = self.repo.seat_items(company_id, int(sub["id"])) if sub is not None and sub["kind"] == "tier" else 0
        return int(value) + extra

    # ------------------------------------------------------------ views
    @staticmethod
    def member_view(m: Row, owner_id: int | None) -> Row:
        return {
            "userId": m["user_id"],
            "username": m["username"],
            "name": m["name"],
            "email": m["email"],
            "lastLogin": iso(m["last_login"]),
            "owner": m["user_id"] == owner_id,
            "seatState": m["seat_state"],
            "suspendedReason": m["suspended_reason"] or None,
        }

    def view(self, account_id: int, company_id: int, with_members: bool = True) -> Row:
        """GET /api/account/seats: the limit, the active seats and every internal member of the company
        (with_members False: the counts only, for every user's trial banner)."""
        self._saas_only()
        members = self.repo.members(account_id, company_id)
        owner = self.repo.owner_id(account_id)
        limit = self.limit(company_id)
        out: Row = {
            "limit": None if limit == UNLIMITED else limit,
            "used": sum(1 for m in members if m["seat_state"] == "active"),
            "suspended": sum(1 for m in members if m["seat_state"] == "suspended"),
            "choiceNeeded": any(m["suspended_reason"] == SUSPENDED_BY_TRIAL for m in members),
        }
        if with_members:
            out["ownerId"] = owner
            out["members"] = [self.member_view(m, owner) for m in keep_order(members, owner)]
        return out

    def _saas_only(self) -> None:
        if not self.saas():
            raise NotFound()  # single-client server: no plan, no seat

    # ------------------------------------------------------------ changes
    def choose(self, account_id: int, company_id: int, p: Row, user_id: int | None) -> Row:
        """PUT /api/account/seats {"keepUserIds": [...]}: these members keep (or get back) a seat, every other
        internal member of the company is suspended. The owner must be in the list; at most the limit.
        403 forbidden/owner (the caller `user_id` is not the account's owner); 422 required/keepUserIds,
        invalid_value/keepUserIds (not a list, over the limit, owner missing), unknown_ref/keepUserIds (not a member
        of the company)."""
        self._saas_only()
        owner_only(self.repo, account_id, user_id)
        raw = p.get("keepUserIds")
        if raw is None:
            raise AppError("required", "keepUserIds")
        if not isinstance(raw, list) or any(isinstance(v, bool) or not isinstance(v, int) for v in raw):
            raise AppError("invalid_value", "keepUserIds")
        keep = set(raw)
        self.repo.lock_company(account_id, company_id)
        members = self.repo.members(account_id, company_id)
        by_id = {m["user_id"]: m for m in members}
        if not keep <= set(by_id):
            raise AppError("unknown_ref", "keepUserIds")
        owner = self.repo.owner_id(account_id)
        limit = self.limit(company_id)
        if owner is not None and owner in by_id and owner not in keep:
            raise AppError("invalid_value", "keepUserIds", detail=cast(Any, {"owner": owner}))
        if limit != UNLIMITED and len(keep) > limit:
            raise AppError("invalid_value", "keepUserIds", detail=cast(Any, {"limit": limit, "used": len(keep)}))
        every = {m["user_id"] for m in members if m["all_companies"]}
        back = [u for u in keep if by_id[u]["seat_state"] != "active"]
        out = [u for u, m in by_id.items() if u not in keep and m["seat_state"] == "active"]
        # the members already suspended stay so, now by the owner's choice (the choice is made)
        chosen = [u for u, m in by_id.items() if u not in keep and m["suspended_reason"] == SUSPENDED_BY_TRIAL]
        self.repo.set_seats(account_id, company_id, back, "active", "", every)
        self.repo.set_seats(account_id, company_id, [*out, *chosen], "suspended", SUSPENDED_BY_OWNER, every)
        self.repo.end_sessions(out)
        return self.view(account_id, company_id)

    def suspend_over_limit(self, account_id: int, company_id: int, reason: str, limit: int | None = None) -> list[int]:
        """Suspend the active seats over the limit (the trial ended, a downgrade applied): the owner keeps one, the
        most recently active keep the others. Their sessions end. Returns the users suspended."""
        limit = self.limit(company_id) if limit is None else limit
        if limit == UNLIMITED:
            return []
        members = [m for m in self.repo.members(account_id, company_id) if m["seat_state"] == "active"]
        if len(members) <= limit:
            return []
        owner = self.repo.owner_id(account_id)
        ordered = keep_order(members, owner)
        keep = max(limit, 1 if any(m["user_id"] == owner for m in members) else 0)
        out = [m["user_id"] for m in ordered[keep:]]
        every = {m["user_id"] for m in members if m["all_companies"]}
        self.repo.set_seats(account_id, company_id, out, "suspended", reason, every)
        self.repo.end_sessions(out)
        return out

    def restore(self, account_id: int, company_id: int) -> list[int]:
        """The company pays again (a paid tier is live, task T8 / T9 calls it after the change): the suspended
        members get their seat back, up to the new limit (most recently active first). Returns the users restored."""
        limit = self.limit(company_id)
        members = self.repo.members(account_id, company_id)
        active = sum(1 for m in members if m["seat_state"] == "active")
        waiting = keep_order([m for m in members if m["seat_state"] == "suspended"], None)
        room = len(waiting) if limit == UNLIMITED else max(0, limit - active)
        back = [m["user_id"] for m in waiting[:room]]
        every = {m["user_id"] for m in members if m["all_companies"]}
        self.repo.set_seats(account_id, company_id, back, "active", "", every)
        return back


class TrialService:
    """The Business trial of a company: start, status, notices and expiry (see the top)."""

    def __init__(
        self,
        repo: TrialRepository,
        seats: SeatService,
        notifier: Notifier,
        saas: Callable[[], bool],
        who: Callable[[], str] = lambda: "",
    ) -> None:
        self.repo, self.seats, self.notifier, self.saas, self.who = repo, seats, notifier, saas, who

    @staticmethod
    def now() -> datetime:
        return clock.utcnow()

    # ------------------------------------------------------------ helpers
    def _event(self, sub: Row, event: str, from_status: str, to_status: str, details: Row | None = None) -> None:
        self.repo.add_event(
            {
                "subscription_id": sub["id"],
                "account_id": sub["account_id"],
                "company_id": sub["company_id"],
                "event": event,
                "from_status": from_status,
                "to_status": to_status,
                "by": (self.who() or "system")[:80],
                "details": details or {},
                "at": self.now(),
            }
        )

    def _start_free(self, account_id: int, company_id: int, details: Row) -> Row:
        """A new Free row, pinned to the published Free version (unpinned when none is published, as the 0052
        backfill rows before the registry seed pins them), with its event `free_started`."""
        free = self.repo.free_plan()
        if free is None:
            raise AppError("trial_unavailable", status=409)  # no Free plan in the catalog: the seed was not run
        now = self.now()
        values = {
            "account_id": account_id,
            "company_id": company_id,
            "plan_id": free["id"],
            "plan_version_id": free.get("version_id"),
            "plan_price_id": None,
            "plan_code": free["code"],
            "plan_name_en": free["name_en"],
            "plan_name_fr": free["name_fr"],
            "modules": [],
            "limits": {},
            "interval_unit": "month",
            "interval_count": 1,
            "amount": 0,
            "currency": "CAD",
            "status": "active",
            "source": "free",
            "kind": "tier",
            "current_period_start": now,
            "created_by": (self.who() or "system")[:80],
            "created_at": now,
            "updated_at": now,
        }
        sub = {**values, "id": self.repo.add_subscription(values)}
        self._event(sub, "free_started", "", "active", details)
        return sub

    def start_free(self, account_id: int, company_id: int) -> bool:
        """A company added to the account starts on Free (decision 0040 §4: each extra company buys its own tier),
        unless it already has a live tier or trial. Nothing on a single-client server. True when a row was made.
        No Free plan in the catalog (the registry seed not run): the company is still added, without a tier row,
        and the account's limits apply to it (capabilities: no tier = the 0038 limits) until a tier is given; adding
        a company never depends on the trial's catalog."""
        if not self.saas() or self.repo.live_tier(company_id) is not None:
            return False
        if self.repo.free_plan() is None:
            logger.warning("PowerERP: no Free plan in the catalog: company %s added without a tier", company_id)
            return False
        self._start_free(account_id, company_id, {"after": "company_added"})
        return True

    @staticmethod
    def _plan_name(row: Row, lang: str) -> str:
        return str((row.get("plan_name_en") if lang == "en" else row.get("plan_name_fr")) or row.get("plan_code") or "")

    # ------------------------------------------------------------ start
    def start(self, account_id: int, company_id: int, user_id: int | None) -> Row:
        """POST /api/account/trial (the owner): see the top. 403 forbidden/owner (`user_id` is not the account's
        owner); 409 trial_used, not_free, trial_unavailable."""
        if not self.saas():
            raise NotFound()
        owner_only(self.repo, account_id, user_id)
        if self.repo.lock_company(account_id, company_id) is None:
            raise NotFound()
        if self.repo.trial(company_id) is not None:
            raise AppError("trial_used", status=409)
        live = self.repo.live_tier(company_id, lock=True)
        if live is not None and (live["kind"] != "tier" or live["tier_rank"] != 0):
            raise AppError("not_free", status=409)
        now = self.now()
        if self.repo.open_checkout(company_id, now):
            raise AppError("not_free", status=409)
        plan = self.repo.trial_plan()
        if plan is None:
            raise AppError("trial_unavailable", status=409)
        ends = now + timedelta(days=int(plan["trial_days"]))
        features: dict[str, int | None] = {
            k: v for k, v in self.repo.version_features(plan["version_id"]).items() if k not in TRIAL_DROPS
        }
        features.update(TRIAL_TERMS)
        if live is not None:
            self.repo.end_subscription(live["id"], "cancelled", now, now)
            self._event(live, "replaced", live["status"], "cancelled", {"by": "trial"})
        values = {
            "account_id": account_id,
            "company_id": company_id,
            "plan_id": plan["id"],
            "plan_version_id": plan["version_id"],
            "plan_price_id": None,
            "plan_code": plan["code"],
            "plan_name_en": plan["name_en"],
            "plan_name_fr": plan["name_fr"],
            "modules": [],
            "limits": {},
            "features": features,
            "interval_unit": "day",
            "interval_count": int(plan["trial_days"]),
            "amount": 0,
            "currency": "CAD",
            "status": "trialing",
            "source": "trial",
            "kind": "trial",
            "current_period_start": now,
            "current_period_end": ends,
            "created_by": (self.who() or "system")[:80],
            "created_at": now,
            "updated_at": now,
        }
        sub = {**values, "id": self.repo.add_subscription(values)}
        self._event(sub, "trial_started", "", "trialing", {"endsAt": iso(ends)})
        self.repo.add_trial(
            {
                "company_id": company_id,
                "account_id": account_id,
                "plan_version_id": plan["version_id"],
                "started_by_id": user_id,
                "started_at": now,
                "ends_at": ends,
                "notices": {},
            }
        )
        runs = int(features.get("trial.ai_runs_total") or 0)
        self.repo.add_bucket(
            {
                "company_id": company_id,
                "meter": "ai_runs",
                "source": "trial",
                "period_start": now,
                "period_end": ends,
                "allowance": runs,
                "used": 0,
                "reserved": 0,
            }
        )
        return {
            "plan": plan["code"],
            "status": "trialing",
            "startedAt": iso(now),
            "endsAt": iso(ends),
            "aiRuns": {"allowance": runs, "used": 0},
        }

    # ------------------------------------------------------------ status
    def status(
        self, account_id: int, company_id: int, lang: str = "fr", members: bool = False, user_id: int | None = None
    ) -> Row:
        """GET /api/account/trial: the tier of the company, whether a trial can start, the trial (countdown, last
        notice, its runs), the read / export mode after it and the seats ({} on a single-client server). members:
        the seats with the list of the members (the account administrators); else only their counts. `owner`
        ({userId, name}) and `isOwner` (the caller `user_id` is the owner): My plan shows Start trial and the seat
        choice to the owner only, and who the owner is to the others. `trialPlan` ({code, name, days}): the plan the
        trial gives (null without one in the catalog)."""
        if not self.saas():
            return {}
        owner_id = self.repo.owner_id(account_id)
        now = self.now()
        live = self.repo.live_tier(company_id)
        trial = self.repo.trial(company_id)
        plan = live["plan_code"] if live is not None else ((self.repo.free_plan() or {}).get("code") or "FREE")
        free = live is None or (live["kind"] == "tier" and live["tier_rank"] == 0)
        offer = self.repo.trial_plan()
        available = trial is None and free and not self.repo.open_checkout(company_id, now) and offer is not None
        out: Row = {
            "plan": plan,
            "planName": self._plan_name(live, lang) if live is not None else plan,
            "kind": live["kind"] if live is not None else "tier",
            "status": live["status"] if live is not None else "active",
            "trialAvailable": available,
            # the plan the trial gives, named in the caller's language (the offer and its confirmation name it)
            "trialPlan": (
                {
                    "code": offer["code"],
                    "name": self._plan_name(
                        {
                            **offer,
                            "plan_code": offer["code"],
                            "plan_name_en": offer["name_en"],
                            "plan_name_fr": offer["name_fr"],
                        },
                        lang,
                    ),
                    "days": int(offer["trial_days"]),
                }
                if offer is not None
                else None
            ),
            "trial": None,
            "readOnlyReason": None,
            "readOnlyUntil": None,
            "seats": self.seats.view(account_id, company_id, members),
            "owner": self.repo.user_brief(owner_id),
            "isOwner": user_id is not None and user_id == owner_id,
        }
        if trial is None:
            return out
        sub = self.repo.trial_subscription(company_id)
        ends = _aware(trial["ends_at"])
        sent = trial["notices"] or {}
        notice = next((key for key, _d, _t in reversed(NOTICES) if key in sent), None)
        bucket = self.repo.bucket(company_id, "ai_runs", "trial", _aware(trial["started_at"]))
        running = trial["ended_at"] is None
        out["trial"] = {
            "plan": sub["plan_code"] if sub is not None else None,
            "planName": self._plan_name(sub, lang) if sub is not None else None,
            "status": "trialing" if running else trial["outcome"],
            "startedAt": iso(trial["started_at"]),
            "endsAt": iso(ends),
            "endedAt": iso(trial["ended_at"]),
            "daysLeft": max(0, -(-int((ends - now).total_seconds()) // 86400)) if running else 0,
            "notice": notice if running else None,
            "aiRuns": (
                {"allowance": bucket["allowance"], "used": bucket["used"], "reserved": bucket["reserved"]}
                if bucket is not None
                else None
            ),
        }
        if trial["outcome"] == "expired" and free:
            until = _aware(trial["ended_at"]) + timedelta(days=platform_settings.readonly_days())
            if now < until:
                out["readOnlyReason"] = "trial_expired"
                out["readOnlyUntil"] = iso(until)
        return out

    # ------------------------------------------------------------ the job: notices and expiry
    def due(self) -> list[Row]:
        """The running trials (the job: then process() each in its own transaction)."""
        return self.repo.running_trials()

    def process(self, company_id: int) -> str | None:
        """One running trial at the clock's time: expire it when its end has come, else send its due notice.
        Returns "expired", the notice sent ("d7", "d23", "d28") or None."""
        now = self.now()
        trial = self.repo.trial(company_id, lock=True)
        if trial is None or trial["ended_at"] is not None:
            return None
        if now >= _aware(trial["ends_at"]):
            self.expire(trial, now)
            return "expired"
        due = due_notices(_aware(trial["started_at"]), _aware(trial["ends_at"]), (trial["notices"] or {}), now)
        if not due:
            return None
        # a job that missed some days sends only the latest notice due; the earlier ones are marked too (each once)
        notices = {**(trial["notices"] or {}), **{key: iso(now) for key in due}}
        self.repo.set_trial(company_id, {"notices": notices})
        key = due[-1]
        sub = self.repo.trial_subscription(company_id)
        if sub is not None:
            self._event(sub, "trial_notice", sub["status"], sub["status"], {"notice": key})
        self._mail_notice(trial, sub, key, now)
        return key

    def _mail_notice(self, trial: Row, sub: Row | None, key: str, now: datetime) -> None:
        template = next(t for k, _d, t in NOTICES if k == key)
        company = self.repo.company(int(trial["company_id"])) or {"name": ""}
        ends = _aware(trial["ends_at"])
        days = max(0, -(-int((ends - now).total_seconds()) // 86400))
        sub = sub or {}

        def values(lang: str) -> Row:
            return {
                "company": company["name"],
                "plan": self._plan_name(sub, lang),
                "ends": day_text(ends, lang),
                "days": days,
                "seats": TRIAL_TERMS["limit.seats"],
            }

        self.notifier.send("trial_notice", template, int(trial["account_id"]), int(trial["company_id"]), values)

    def expire(self, trial: Row, now: datetime) -> None:
        """The trial's end without a paid start: the trial row `expired`, outcome `expired`, a new Free row, the
        seats over the Free limit suspended. A paid tier already live (the checkout converted it): outcome
        `converted`, nothing else."""
        company_id, account_id = int(trial["company_id"]), int(trial["account_id"])
        live = self.repo.live_tier(company_id, lock=True)
        if live is not None and live["kind"] == "tier" and live["tier_rank"] != 0:
            self.repo.set_trial(company_id, {"outcome": "converted", "ended_at": now})
            return
        sub = self.repo.trial_subscription(company_id, lock=True)
        if sub is not None and sub["status"] == "trialing":
            self.repo.end_subscription(sub["id"], "expired", _aware(trial["ends_at"]), now)
            self._event(sub, "trial_expired", "trialing", "expired")
        self.repo.set_trial(company_id, {"outcome": "expired", "ended_at": now})
        free = live if live is not None and live["kind"] == "tier" else None
        if free is None:
            free = self._start_free(account_id, company_id, {"after": "trial"})
        suspended = self.seats.suspend_over_limit(
            account_id, company_id, SUSPENDED_BY_TRIAL, self.seats.limit_of(company_id, free)
        )
        if suspended:
            logger.info("PowerERP: trial of company %s ended, %d seat(s) suspended", company_id, len(suspended))


class InactivityService:
    """The purge clock of 0040 §8: `inactive_purge_days` without any member login, notices ahead (see the top)."""

    def __init__(self, repo: TrialRepository, notifier: Notifier, notify: bool = True) -> None:
        """`notify` False: the purge day only (accounts.purge_after, shown in My plan); the notices are then mailed by
        the job that purges (powererp/modules/account "account.purge"), so an account never gets two."""
        self.repo, self.notifier, self.notify = repo, notifier, notify

    @staticmethod
    def now() -> datetime:
        return clock.utcnow()

    @staticmethod
    def purge_day(last: datetime, days: int) -> date:
        """The day the purge is due: the last login (or the account's creation) + the days, in the business zone."""
        return (_aware(last).astimezone(business_tz()) + timedelta(days=days)).date()

    def due(self) -> list[Row]:
        return self.repo.account_activity()

    def process(self, account: Row) -> int | None:
        """One account: set (or clear) its purge day and send the notice due. Returns the days ahead of the notice
        sent, else None."""
        days = platform_settings.inactive_purge_days()
        notices = platform_settings.inactive_purge_notice_days()
        last = account["last_login"] or account["created_at"]
        day = self.purge_day(last, days)
        today = clock.utcnow().astimezone(business_tz()).date()
        window = max(notices, default=0)
        want = day if today >= day - timedelta(days=window) else None
        if want != account["purge_after"]:
            self.repo.set_purge_after(int(account["id"]), want)
        if want is None or not self.notify:
            return None
        due = [n for n in notices if today >= day - timedelta(days=n)]
        if not due:
            return None
        ahead = min(due)  # the closest notice: the earlier ones were sent before (or are past)
        since = datetime.combine(day - timedelta(days=ahead), time(0), tzinfo=business_tz()).astimezone(UTC)
        if self.repo.notices_sent(int(account["id"]), "purge_notice", since):
            return None
        left = max(0, (day - today).days)

        def values(lang: str) -> Row:
            return {"account": account["name"], "date": day_text(day, lang), "days": left}

        self.notifier.send("purge_notice", "purge_notice", int(account["id"]), None, values)
        return ahead


class OwnerService:
    """The owner of the account (decision 0040 §16, wave 6 notes): stored in accounts.owner_user_id at the sign-up
    verification (backfilled by migration 0063 with the oldest active administrator). Only the owner starts the trial,
    chooses the seats and hands the account over; another administrator cannot deactivate, demote or delete the
    owner (auth UserService, 409 owner_protected). SaaS only: a single-client server answers 404."""

    def __init__(self, repo: TrialRepository, saas: Callable[[], bool]) -> None:
        self.repo, self.saas = repo, saas

    def owner_of(self, account_id: int) -> int | None:
        """The owner's user id (None: the account has no active administrator); None on a single-client server,
        where nobody is protected as the owner (as before)."""
        return self.repo.owner_id(account_id) if self.saas() else None

    def view(self, account_id: int, user_id: int | None) -> Row:
        owner = self.repo.owner_id(account_id)
        return {"owner": self.repo.user_brief(owner), "isOwner": user_id is not None and user_id == owner}

    def transfer(self, account_id: int, p: Row, user_id: int | None) -> tuple[Row, int]:
        """POST /api/account/owner {"userId": n}: the owner hands the account to another active administrator of the
        account who signs in with a password. The account row is locked, then the caller is checked as the owner
        again. 404 single-client server; 403 forbidden/owner (the caller is not the owner); 422 required/userId,
        invalid_value/userId (not a whole number; the owner itself; not an active administrator who signs in),
        unknown_ref/userId (not a user of the account). Returns the new view and the previous owner (the route
        audits owner_transferred)."""
        if not self.saas():
            raise NotFound()
        raw = p.get("userId")
        if raw is None or raw == "":
            raise AppError("required", "userId")
        if isinstance(raw, bool) or not isinstance(raw, int):
            raise AppError("invalid_value", "userId")
        self.repo.lock_account(account_id)
        owner_only(self.repo, account_id, user_id)  # on the locked account: a transfer at the same time ran first
        assert user_id is not None
        if raw == user_id:
            raise AppError("invalid_value", "userId", detail="already_owner")
        target = self.repo.owner_candidate(account_id, raw)
        if target is None:
            raise AppError("unknown_ref", "userId")
        if not target["eligible"]:
            raise AppError("invalid_value", "userId", detail="not_admin")
        self.repo.set_owner(account_id, raw)
        return self.view(account_id, user_id), user_id
