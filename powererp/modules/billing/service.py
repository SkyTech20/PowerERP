"""Plans and prices (the operator's catalog), subscriptions of the accounts (activated by hand by the operator until
Stripe), My plan, and the platform settings (docs/decisions/0038 sections 3, 5 and 7).

Rules:
- a plan unlocks modules (core/modules.py MODULES) and gives limits (LIMITS, -1 = unlimited); a plan with neither
  gives nothing (422 required/modules); a public, active plan needs an active price;
- a price is never changed once written in its amount, interval or currency: a change is a new row and the old one
  is deactivated; a price left out of the list is deactivated, never deleted (subscriptions keep their price);
- a subscription keeps a snapshot of what was bought (plan code and names, modules, limits, interval, amount): a
  later edit of the plan never changes it; one live subscription (active, past_due, suspended) per plan and account;
- the modules of the account's live subscriptions plus the new plan's must hold MODULE_REQUIRES (409 module_requires);
- the expiry job turns the live subscriptions past their period (past_due: past the grace days) into `expired`.
"""

from __future__ import annotations

import calendar
import re
from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, cast
from zoneinfo import ZoneInfo

from powererp.core import entitlements, platform_settings
from powererp.core.errors import AppError, NotFound
from powererp.core.mail import HOST, REGION, encrypt_secret
from powererp.core.modules import LIMITS, MODULE_BY_KEY, MODULE_KEYS, MODULE_REQUIRES, MODULES, missing_requirement
from powererp.core.values import business_tz, text
from powererp.models.billing import CURRENCIES, INTERVAL_UNITS

from .repository import LIVE, BillingRepository

Row = dict[str, Any]
CODE = re.compile(r"^[A-Z0-9_-]{1,30}$")
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_AMOUNT = Decimal("9999999999.99")  # NUMERIC(12, 2)


def iso(value: datetime | None) -> str | None:
    """An instant as ISO 8601 UTC ("2027-12-01T05:00:00Z")."""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def add_interval(start: datetime, unit: str, count: int) -> datetime:
    """start + count units (a month keeps the day, the last day of a shorter month when it has none)."""
    if unit == "day":
        return start + timedelta(days=count)
    if unit == "week":
        return start + timedelta(weeks=count)
    months = count * (12 if unit == "year" else 1)
    month0 = start.month - 1 + months
    year, month = start.year + month0 // 12, month0 % 12 + 1
    day = min(start.day, calendar.monthrange(year, month)[1])
    return start.replace(year=year, month=month, day=day)


def parse_instant(value: Any, field: str, tz: ZoneInfo | None = None) -> datetime:
    """A day "YYYY-MM-DD" (its midnight in the business time zone) or an ISO 8601 instant: 422 invalid_date/field."""
    raw = text(value)
    try:
        if len(raw) == 10:
            day = date.fromisoformat(raw)
            return datetime.combine(day, time(0), tzinfo=tz or business_tz()).astimezone(UTC)
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        raise AppError("invalid_date", field) from None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=tz or business_tz())
    return parsed.astimezone(UTC)


def _int(value: Any, field: str, low: int, high: int) -> int:
    if isinstance(value, bool):
        raise AppError("invalid_value", field)
    try:
        number = int(text(value)) if not isinstance(value, int) else value
    except ValueError:
        raise AppError("invalid_value", field) from None
    if not low <= number <= high:
        raise AppError("invalid_value", field)
    return number


def _flag(value: Any, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return text(value).lower() in ("1", "true", "yes", "on")


def _lang_name(row: Row, en: str, fr: str, lang: str) -> str:
    return text(row.get(en) if lang == "en" and row.get(en) else row.get(fr)) or text(row.get(en))


# ---------------------------------------------------------------- plans


class PlanService:
    """Platform > Plans: the plans, their modules, limits and prices."""

    def __init__(self, repo: BillingRepository) -> None:
        self.repo = repo

    @staticmethod
    def price_view(p: Row) -> Row:
        return {
            "id": p["id"],
            "labelEn": p["label_en"],
            "labelFr": p["label_fr"],
            "interval": {"unit": p["interval_unit"], "count": int(p["interval_count"])},
            "amount": BillingRepository.money(p["amount"]),
            "currency": p["currency"],
            "active": bool(p["active"]),
            "sort": int(p["sort"]),
            "stripePriceId": p["stripe_price_id"] or "",
        }

    def view(self, plan: Row) -> Row:
        return {
            "id": plan["id"],
            "code": plan["code"],
            "nameEn": plan["name_en"],
            "nameFr": plan["name_fr"],
            "descEn": plan["desc_en"],
            "descFr": plan["desc_fr"],
            "public": bool(plan["public"]),
            "active": bool(plan["active"]),
            "sort": int(plan["sort"]),
            "modules": [m for m in MODULE_KEYS if m in plan["modules"]],
            "limits": {k: plan["limits"][k] for k in LIMITS if k in plan["limits"]},
            "prices": [self.price_view(p) for p in plan["prices"]],
        }

    def all(self) -> list[Row]:
        return [self.view(p) for p in self.repo.plans()]

    def get(self, plan_id: int) -> Row:
        plan = self.repo.plan(plan_id)
        if plan is None:
            raise NotFound()
        return self.view(plan)

    # ------------------------------------------------------------ validation
    @staticmethod
    def _modules(value: Any) -> list[str]:
        if value is None:
            return []
        if not isinstance(value, list):
            raise AppError("invalid_value", "modules")
        out: list[str] = []
        for m in value:
            key = text(m).lower()
            if key not in MODULE_BY_KEY:
                raise AppError("unknown_module", "modules", detail=text(m))
            if key not in out:
                out.append(key)
        return [m for m in MODULE_KEYS if m in out]

    @staticmethod
    def _limits(value: Any) -> dict[str, int]:
        if value is None:
            return {}
        if not isinstance(value, dict):
            raise AppError("invalid_value", "limits")
        out: dict[str, int] = {}
        for key, raw in value.items():
            if key not in LIMITS:
                raise AppError("unknown_limit", "limits", detail=text(key))
            if raw is None or raw == "":
                continue
            out[key] = _int(raw, "limits", -1, 1_000_000)
        return out

    @staticmethod
    def _price(p: Any) -> Row:
        """The fields of a price sent by the screen, checked."""
        if not isinstance(p, dict):
            raise AppError("invalid_value", "prices")
        interval: Row = p["interval"] if isinstance(p.get("interval"), dict) else {}
        unit = text(interval.get("unit")).lower()
        if unit not in INTERVAL_UNITS:
            raise AppError("invalid_choice", "interval.unit")
        count = _int(interval.get("count", 1), "interval.count", 1, 365)
        raw = text(p.get("amount"))
        if raw == "":
            raise AppError("required", "amount")
        try:
            amount = Decimal(raw)
        except InvalidOperation:
            raise AppError("invalid_value", "amount") from None
        if not amount.is_finite() or amount > MAX_AMOUNT:
            raise AppError("invalid_value", "amount")
        if amount < 0:
            raise AppError("negative", "amount")
        currency = text(p.get("currency") or "CAD").upper()
        if currency not in CURRENCIES:
            raise AppError("invalid_choice", "currency")
        return {
            "interval_unit": unit,
            "interval_count": count,
            "amount": amount.quantize(Decimal("0.01")),
            "currency": currency,
            "label_en": text(p.get("labelEn"))[:100],
            "label_fr": text(p.get("labelFr"))[:100],
            "active": _flag(p.get("active"), True),
            "sort": _int(p.get("sort") or 0, "sort", -1_000_000, 1_000_000),
            "stripe_price_id": text(p.get("stripePriceId")) or None,
        }

    def _fields(self, p: Row, old: Row | None) -> Row:
        def pick(key: str, col: str, default: Any) -> Any:
            return p[key] if key in p else (old[col] if old is not None else default)

        name_fr = text(pick("nameFr", "name_fr", ""))[:100]
        name_en = text(pick("nameEn", "name_en", ""))[:100]
        if not name_fr and not name_en:
            raise AppError("required", "nameFr")
        return {
            "name_fr": name_fr or name_en,
            "name_en": name_en or name_fr,
            "desc_fr": text(pick("descFr", "desc_fr", "")),
            "desc_en": text(pick("descEn", "desc_en", "")),
            "public": _flag(p.get("public"), bool(old["public"]) if old is not None else True),
            "active": _flag(p.get("active"), bool(old["active"]) if old is not None else True),
            "sort": _int(pick("sort", "sort", 0) or 0, "sort", -1_000_000, 1_000_000),
        }

    # ------------------------------------------------------------ writes
    def create(self, p: Row) -> Row:
        code = text(p.get("code")).upper()
        if not code:
            raise AppError("required", "code")
        if not CODE.match(code):
            raise AppError("invalid_value", "code")
        fields = self._fields(p, None)
        modules, limits = self._modules(p.get("modules")), self._limits(p.get("limits"))
        if not modules and not limits:
            raise AppError("required", "modules")
        prices = [self._price(x) for x in self._price_list(p)]
        self._check_offered(fields, [x["active"] for x in prices])
        if self.repo.code_taken(code):
            raise AppError("duplicate", "code", status=409)
        plan_id = self.repo.insert_plan({"code": code, **fields})
        self.repo.set_modules(plan_id, modules)
        self.repo.set_limits(plan_id, limits)
        for price in prices:
            self.repo.insert_price({"plan_id": plan_id, **price})
        return self.get(plan_id)

    @staticmethod
    def _price_list(p: Row) -> list[Any]:
        prices = p.get("prices")
        if prices is None:
            return []
        if not isinstance(prices, list):
            raise AppError("invalid_value", "prices")
        return prices

    @staticmethod
    def _check_offered(fields: Row, actives: list[bool]) -> None:
        if fields["active"] and fields["public"] and not any(actives):
            raise AppError("required", "prices")  # offered in My plan: it needs a price

    def update(self, plan_id: int, p: Row) -> Row:
        old = self.repo.plan(plan_id)
        if old is None:
            raise NotFound()
        fields = self._fields(p, old)
        modules = self._modules(p["modules"]) if "modules" in p else list(old["modules"])
        limits = self._limits(p["limits"]) if "limits" in p else dict(old["limits"])
        if not modules and not limits:
            raise AppError("required", "modules")
        existing = {x["id"]: x for x in old["prices"]}
        plan_prices: list[tuple[int | None, Row]] = []  # (id of an existing price or None, checked fields)
        if "prices" in p:
            for x in self._price_list(p):
                checked = self._price(x)
                raw = x.get("id")
                pid: int | None = None
                if raw not in (None, ""):
                    try:
                        pid = int(raw)
                    except (TypeError, ValueError):
                        raise AppError("unknown_ref", "prices", detail=text(raw)) from None
                    if pid not in existing:
                        raise AppError("unknown_ref", "prices", detail=str(pid))
                plan_prices.append((pid, checked))
            actives = [c["active"] for _pid, c in plan_prices]
        else:
            actives = [bool(x["active"]) for x in old["prices"]]
        self._check_offered(fields, actives)
        self.repo.update_plan(plan_id, fields)
        self.repo.set_modules(plan_id, modules)
        self.repo.set_limits(plan_id, limits)
        if "prices" in p:
            self._save_prices(plan_id, existing, plan_prices)
        return self.get(plan_id)

    def _save_prices(self, plan_id: int, existing: dict[int, Row], sent: list[tuple[int | None, Row]]) -> None:
        kept: set[int] = set()
        for pid, fields in sent:
            if pid is None:
                self.repo.insert_price({"plan_id": plan_id, **fields})
                continue
            kept.add(pid)
            old = existing[pid]
            same = (
                old["interval_unit"] == fields["interval_unit"]
                and int(old["interval_count"]) == fields["interval_count"]
                and Decimal(str(old["amount"])) == fields["amount"]
                and old["currency"] == fields["currency"]
            )
            if same:
                self.repo.update_price(pid, fields)
            else:  # what is sold changed: a new price, the old one stays for the subscriptions that have it
                self.repo.update_price(pid, {"active": False})
                self.repo.insert_price({"plan_id": plan_id, **{**fields, "stripe_price_id": None}})
        for pid, old in existing.items():
            if pid not in kept and old["active"]:
                self.repo.update_price(pid, {"active": False})

    def delete(self, plan_id: int) -> None:
        if self.repo.plan(plan_id) is None:
            raise NotFound()
        if self.repo.plan_in_use(plan_id):
            raise AppError("in_use", status=409)  # subscribed once: deactivate it (active: false) instead
        self.repo.delete_plan(plan_id)


# ---------------------------------------------------------------- subscriptions


class SubscriptionService:
    """The subscriptions of the accounts: the operator activates, suspends, resumes, renews and cancels them; the
    account sees them in My plan and asks for a plan; the expiry job ends them."""

    def __init__(
        self,
        repo: BillingRepository,
        plans: PlanService,
        who: Callable[[], str],
        notify: Callable[[str, Row], None] | None = None,
    ) -> None:
        """who(): the user name written in the events; notify(event, details): called after a request of a plan
        (the e-mail to the operator, when the mail service is there)."""
        self.repo, self.plans, self.who, self.notify = repo, plans, who, notify

    # ------------------------------------------------------------ views
    def read_only_until(self, sub: Row) -> str | None:
        """The last day the modules of a subscription that stopped writing can be read; None while it writes."""
        until = entitlements.write_until(self._as_rule(sub), platform_settings.billing_grace_days())
        if sub["status"] in ("active", "past_due") and (until is None or entitlements.now() < until):
            return None
        end = sub["ended_at"] or until or sub["current_period_end"]
        if end is None:
            return None
        return (end + timedelta(days=platform_settings.readonly_days())).date().isoformat()

    def view(self, sub: Row, lang: str = "fr") -> Row:
        return {
            "id": sub["id"],
            "accountId": sub["account_id"],
            "planId": sub["plan_id"],
            "priceId": sub["plan_price_id"],
            "planCode": sub["plan_code"],
            "planName": sub["plan_name_en"] if lang == "en" else sub["plan_name_fr"],
            "planNameEn": sub["plan_name_en"],
            "planNameFr": sub["plan_name_fr"],
            "status": sub["status"],
            "interval": {"unit": sub["interval_unit"], "count": int(sub["interval_count"])},
            "amount": BillingRepository.money(sub["amount"]),
            "currency": sub["currency"],
            "modules": [m for m in MODULE_KEYS if m in (sub["modules"] or [])],
            "limits": dict(sub["limits"] or {}),
            "source": sub["source"],
            "currentPeriodStart": iso(sub["current_period_start"]),
            "currentPeriodEnd": iso(sub["current_period_end"]),
            "cancelAtPeriodEnd": bool(sub["cancel_at_period_end"]),
            "endedAt": iso(sub["ended_at"]),
            "readOnlyUntil": self.read_only_until(sub),
            "notes": sub["notes"] or "",
            "createdBy": sub["created_by"] or "",
            "createdAt": iso(sub["created_at"]),
        }

    @staticmethod
    def _as_rule(sub: Row) -> entitlements.Subscription:
        return entitlements.Subscription(
            sub["status"],
            tuple(sub["modules"] or ()),
            dict(sub["limits"] or {}),
            sub["current_period_end"],
            sub["ended_at"],
        )

    def _offered(self, lang: str) -> list[Row]:
        out = []
        for plan in self.repo.plans():
            prices = [p for p in plan["prices"] if p["active"]]
            if not (plan["public"] and plan["active"] and prices):
                continue
            out.append(
                {
                    "code": plan["code"],
                    "name": _lang_name(plan, "name_en", "name_fr", lang),
                    "description": _lang_name(plan, "desc_en", "desc_fr", lang),
                    "modules": [m for m in MODULE_KEYS if m in plan["modules"]],
                    "limits": {k: plan["limits"][k] for k in LIMITS if k in plan["limits"]},
                    "prices": [
                        {
                            "id": p["id"],
                            "label": _lang_name(p, "label_en", "label_fr", lang),
                            "interval": {"unit": p["interval_unit"], "count": int(p["interval_count"])},
                            "amount": BillingRepository.money(p["amount"]),
                            "currency": p["currency"],
                        }
                        for p in prices
                    ],
                }
            )
        return out

    def account_plan(self, account_id: int, lang: str = "fr") -> Row:
        """GET /api/account/plan: the account's subscriptions, what it may use now, and the plans it can ask for."""
        ent = entitlements.of_account(account_id)
        return {
            "subscriptions": [self.view(s, lang) for s in self.repo.subscriptions(account_id)],
            "modules": [m for m in MODULE_KEYS if m in ent.write],
            "readOnly": {m: {"until": until.isoformat() if until else None} for m, until in ent.read_only.items()},
            "limits": entitlements.usage(account_id),
            "purgeAfter": ent.purge_after.isoformat() if ent.purge_after else None,
            "available": self._offered(lang),
        }

    # ------------------------------------------------------------ the account asks
    def _plan_and_price(self, plan_code: str, price_id: Any, offered_only: bool) -> tuple[Row, Row]:
        plan = self.repo.plan_by_code(text(plan_code)) if text(plan_code) else None
        if plan is None or (offered_only and not (plan["public"] and plan["active"])):
            raise NotFound()
        try:
            pid = int(price_id)
        except (TypeError, ValueError):
            raise AppError("unknown_ref", "priceId") from None
        price = next((p for p in plan["prices"] if p["id"] == pid and p["active"]), None)
        if price is None:
            raise AppError("unknown_ref", "priceId")
        return plan, price

    def request(self, account_id: int, p: Row) -> Row:
        """POST /api/account/plan/request: the account asks for a plan at a price (event `requested`); the operator
        activates it (Stripe Checkout later)."""
        plan, price = self._plan_and_price(text(p.get("planCode")), p.get("priceId"), offered_only=True)
        if self.repo.live_subscription(account_id, plan["id"]) is not None:
            raise AppError("already_subscribed", "planCode", status=409)
        details = {
            "planCode": plan["code"],
            "priceId": price["id"],
            "amount": BillingRepository.money(price["amount"]),
            "currency": price["currency"],
            "interval": {"unit": price["interval_unit"], "count": int(price["interval_count"])},
        }
        self.repo.add_event({"account_id": account_id, "event": "requested", "by": self.who(), "details": details})
        if self.notify is not None:
            self.notify("requested", {"accountId": account_id, **details})
        return {"status": "requested"}

    # ------------------------------------------------------------ the operator
    def _event(self, sub: Row, event: str, to_status: str, details: Row | None = None) -> None:
        self.repo.add_event(
            {
                "subscription_id": sub["id"],
                "account_id": sub["account_id"],
                "event": event,
                "from_status": sub["status"],
                "to_status": to_status,
                "by": self.who(),
                "details": details or {},
            }
        )

    def subscribe(self, account_id: int, p: Row) -> Row:
        """POST /api/platform/accounts/<id>/subscriptions: an active subscription, with the snapshot of now."""
        account = self.repo.account(account_id, lock=True)  # two activations at once: one after the other
        if account is None:
            raise NotFound()
        plan, price = self._plan_and_price(text(p.get("planCode")), p.get("priceId"), offered_only=False)
        if not plan["active"]:
            raise AppError("inactive", "planCode", status=409)
        if self.repo.live_subscription(account_id, plan["id"]) is not None:
            raise AppError("already_subscribed", "planCode", status=409)
        combined = set(plan["modules"])
        for sub in self.repo.subscriptions(account_id):
            if sub["status"] in LIVE:
                combined.update(sub["modules"] or [])
        missing = missing_requirement(combined)
        if missing is not None:
            raise AppError(
                "module_requires",
                "planCode",
                status=409,
                detail=cast(Any, {"module": missing[0], "requires": missing[1]}),
            )
        start = parse_instant(p["periodStart"], "periodStart") if text(p.get("periodStart")) else entitlements.now()
        if text(p.get("periodEnd")):
            end = parse_instant(p["periodEnd"], "periodEnd")
        else:
            end = add_interval(start, price["interval_unit"], int(price["interval_count"]))
        if end <= start:
            raise AppError("invalid_date", "periodEnd")
        sub_id = self.repo.insert_subscription(
            {
                "account_id": account_id,
                "plan_id": plan["id"],
                "plan_price_id": price["id"],
                "plan_code": plan["code"],
                "plan_name_en": plan["name_en"],
                "plan_name_fr": plan["name_fr"],
                "modules": [m for m in MODULE_KEYS if m in plan["modules"]],
                "limits": dict(plan["limits"]),
                "interval_unit": price["interval_unit"],
                "interval_count": int(price["interval_count"]),
                "amount": price["amount"],
                "currency": price["currency"],
                "status": "active",
                "source": "manual",
                "current_period_start": start,
                "current_period_end": end,
                "notes": text(p.get("notes")),
                "created_by": self.who(),
            }
        )
        sub = cast(Row, self.repo.subscription(sub_id))
        self._event({**sub, "status": ""}, "activated", "active", {"priceId": price["id"]})
        if account["purge_after"] is not None and account["status"] != "closing":  # closing: its date stands (0051)
            self.repo.set_account(account_id, {"purge_after": None})  # writing again: no purge scheduled
        entitlements.forget()
        return self.view(sub)

    def act(self, sub_id: int, action: str, p: Row) -> Row:
        """POST /api/platform/subscriptions/<id>/<action>: suspend, resume, renew, cancel. 409 invalid_status (detail =
        the current status) when the action does not apply."""
        sub = self.repo.subscription(sub_id, lock=True)
        if sub is None:
            raise NotFound()
        status, now = sub["status"], entitlements.now()
        reason = text(p.get("reason"))
        if action == "suspend":
            if status not in ("active", "past_due"):
                raise AppError("invalid_status", status=409, detail=status)
            values: Row = {"status": "suspended", "ended_at": now}
            self._event(sub, "suspended", "suspended", {"reason": reason})
        elif action == "resume":
            if status != "suspended":
                raise AppError("invalid_status", status=409, detail=status)
            values = {"status": "active", "ended_at": None}
            self._event(sub, "resumed", "active", {"reason": reason})
        elif action == "renew":
            if status not in ("active", "past_due"):
                raise AppError("invalid_status", status=409, detail=status)
            if not text(p.get("periodEnd")):
                raise AppError("required", "periodEnd")
            end = parse_instant(p["periodEnd"], "periodEnd")
            start = sub["current_period_end"] or now
            if end <= max(start, now):
                raise AppError("invalid_date", "periodEnd")
            values = {
                "status": "active",
                "current_period_start": start,
                "current_period_end": end,
                "cancel_at_period_end": False,
                "ended_at": None,
            }
            self._event(sub, "renewed", "active", {"periodEnd": iso(end)})
        elif action == "cancel":
            if status not in LIVE:
                raise AppError("invalid_status", status=409, detail=status)
            at_end = _flag(p.get("atPeriodEnd"), False) and status != "suspended"
            if at_end and sub["current_period_end"] is not None:
                values = {"cancel_at_period_end": True}
                self._event(sub, "cancelled", status, {"atPeriodEnd": True, "reason": reason})
            else:
                values = {"status": "cancelled", "ended_at": sub["ended_at"] or now, "cancel_at_period_end": False}
                self._event(sub, "cancelled", "cancelled", {"atPeriodEnd": False, "reason": reason})
        else:
            raise NotFound()
        self.repo.update_subscription(sub_id, values)
        entitlements.forget()
        return self.view(cast(Row, self.repo.subscription(sub_id)))

    def expire_due(self, now: datetime | None = None) -> int:
        """The expiry job (daily): live subscriptions past their write access become `expired` (ended_at = the end of
        their access). Returns how many."""
        now = now or entitlements.now()
        grace = platform_settings.billing_grace_days()
        count = 0
        for sub in self.repo.due(now, grace):
            end = entitlements.write_until(self._as_rule(sub), grace) or now
            self.repo.update_subscription(sub["id"], {"status": "expired", "ended_at": end})
            self.repo.add_event(
                {
                    "subscription_id": sub["id"],
                    "account_id": sub["account_id"],
                    "event": "expired",
                    "from_status": sub["status"],
                    "to_status": "expired",
                    "by": "system",
                    "details": {"periodEnd": iso(sub["current_period_end"])},
                }
            )
            count += 1
        return count


# ---------------------------------------------------------------- accounts (operator)


class AccountService:
    """Platform > Accounts: the list, the detail, and the suspension of a whole account."""

    def __init__(self, repo: BillingRepository, subs: SubscriptionService, who: Callable[[], str]) -> None:
        self.repo, self.subs, self.who = repo, subs, who

    @staticmethod
    def _tier(t: Row) -> Row:
        return {
            "companyId": t["company_id"],
            "company": t["company_name"],
            "planCode": t["plan_code"],
            "planNameEn": t["plan_name_en"],
            "planNameFr": t["plan_name_fr"],
            "kind": t["kind"],
            "status": t["status"],
            "endsAt": iso(t["current_period_end"]) if t["kind"] == "trial" else None,
        }

    def _summary(self, a: Row, users: int, live: int, tiers: list[Row] | None = None, platform: bool = False) -> Row:
        """tiers: the SaaS v2 plan (tier or trial) of each company; platform: the platform's own account (it holds an
        operator), not a client."""
        ent = entitlements.of_account(int(a["id"]))
        limit = int(ent.limits.get("max_branches", LIMITS["max_branches"]))
        return {
            "id": a["id"],
            "name": a["name"],
            "status": a["status"],
            "createdAt": iso(a["created_at"]),
            "modules": [m for m in MODULE_KEYS if m in ent.write],
            "readOnly": {m: {"until": u.isoformat() if u else None} for m, u in ent.read_only.items()},
            "branches": {
                "limit": None if limit == -1 else limit,
                "used": entitlements.used(int(a["id"]), "max_branches"),
            },
            "users": users,
            "subscriptions": live,
            "tiers": [self._tier(t) for t in tiers or []],
            "platform": platform,
            "purgeAfter": ent.purge_after.isoformat() if ent.purge_after else None,
        }

    def search(self, q: str = "", status: str = "", page: int = 1, size: int = 25) -> Row:
        rows = self.repo.accounts(q, status)
        size = max(1, min(size, 100))
        page = max(1, page)
        chunk = rows[(page - 1) * size : page * size]
        ids = [int(a["id"]) for a in chunk]
        users, live = self.repo.user_counts(ids), self.repo.live_counts(ids)
        tiers, ops = self.repo.tiers(ids), self.repo.operator_accounts(ids)
        return {
            "total": len(rows),
            "page": page,
            "size": size,
            "items": [
                self._summary(
                    a,
                    users.get(int(a["id"]), 0),
                    live.get(int(a["id"]), 0),
                    tiers.get(int(a["id"]), []),
                    int(a["id"]) in ops,
                )
                for a in chunk
            ],
        }

    def get(self, account_id: int) -> Row:
        a = self.repo.account(account_id)
        if a is None:
            raise NotFound()
        subs = self.repo.subscriptions(account_id)
        events = self.repo.events(account_id)
        live_codes = {s["plan_code"] for s in subs if s["status"] in LIVE}
        pending = [
            e
            for e in events
            if e["event"] == "requested" and text((e["details"] or {}).get("planCode")) not in live_codes
        ]
        seen: set[str] = set()
        requests = []
        for e in pending:  # the latest request of each plan
            code = text(e["details"].get("planCode"))
            if code not in seen:
                seen.add(code)
                requests.append({"at": iso(e["at"]), "by": e["by"], **e["details"]})
        users = self.repo.user_counts([account_id]).get(account_id, 0)
        live = sum(1 for s in subs if s["status"] in LIVE)
        tiers = self.repo.tiers([account_id]).get(account_id, [])
        return {
            **self._summary(a, users, live, tiers, account_id in self.repo.operator_accounts([account_id])),
            "lang": a["lang"],
            "billingEmail": a["billing_email"],
            "isDemo": bool(a["is_demo"]),
            "closedAt": iso(a["closed_at"]),
            "companies": [
                {"id": c["id"], "code": c["code"], "name": c["name"]} for c in self.repo.companies(account_id)
            ],
            "limits": entitlements.usage(account_id),
            "subscriptions": [self.subs.view(s) for s in subs],
            "events": [
                {
                    "id": e["id"],
                    "subscriptionId": e["subscription_id"],
                    "at": iso(e["at"]),
                    "event": e["event"],
                    "fromStatus": e["from_status"],
                    "toStatus": e["to_status"],
                    "by": e["by"],
                    "details": e["details"] or {},
                }
                for e in events
            ],
            "requests": requests,
        }

    def act(self, account_id: int, action: str) -> Row:
        """POST /api/platform/accounts/<id>/suspend|resume: the whole account (its modules become read only)."""
        a = self.repo.account(account_id, lock=True)
        if a is None:
            raise NotFound()
        if action == "suspend":
            if a["status"] != "active":
                raise AppError("invalid_status", status=409, detail=a["status"])
            self.repo.set_account(account_id, {"status": "suspended"})
        elif action == "resume":
            if a["status"] != "suspended":
                raise AppError("invalid_status", status=409, detail=a["status"])
            self.repo.set_account(account_id, {"status": "active"})
        else:
            raise NotFound()
        entitlements.forget()
        return self.get(account_id)


# ---------------------------------------------------------------- platform settings


class PlatformSettingsService:
    """Platform > Settings (GET|PUT /api/platform/settings): read-only and purge days, grace days, policy notice
    days, the Turnstile site key, the platform mail sender and the daily mail cap. The secrets of the sender are
    encrypted (ERP_SECRETS_KEY: 503 secrets_unavailable without it) and never returned. The one path that checks and
    writes these settings (core/mail.py only reads the sender, to send)."""

    NUMBER_FIELDS = {
        "readonlyDays": ("readonly_days", 1, 3650),
        "purgeDays": ("purge_days", 1, 3650),
        "billingGraceDays": ("billing_grace_days", 1, 3650),
        "policyNoticeDays": ("policy_notice_days", 1, 3650),
        "mailDailyCap": ("mail_daily_cap", 0, 100_000_000),
        "inactivePurgeDays": ("inactive_purge_days", 30, 3650),  # 0040 section 8: no member login for that long
    }

    def __init__(self, turnstile_secret_set: Callable[[], bool]) -> None:
        self.turnstile_secret_set = turnstile_secret_set

    def get(self) -> Row:
        mail = platform_settings.mail_stored()
        return {
            **{api: platform_settings.number(name) for api, (name, _lo, _hi) in self.NUMBER_FIELDS.items()},
            "inactivePurgeNoticeDays": platform_settings.inactive_purge_notice_days(),
            "turnstileSiteKey": platform_settings.turnstile_site_key(),
            "turnstileSecretSet": self.turnstile_secret_set(),
            "mail": {
                "provider": mail["provider"],
                "region": mail["region"],
                "accessKeyId": mail["access_key_id"],
                "hasSecret": bool(mail["secret_access_key_enc"]),
                "host": mail["host"],
                "port": mail["port"],
                "security": mail["security"],
                "username": mail["username"],
                "hasPassword": bool(mail["password_enc"]),
                "fromAddress": mail["from_address"],
                "fromName": mail["from_name"],
            },
        }

    @staticmethod
    def _secret(sent: Any, stored: str, field: str) -> str:
        """The encrypted value to keep: the stored one when not sent, "" when cleared, else the new one encrypted."""
        if sent is None:
            return stored
        value = text(sent)
        if value == "":
            return ""
        return encrypt_secret(value, field)  # 503 secrets_unavailable/<field> without ERP_SECRETS_KEY

    def _mail(self, m: Any) -> Row:
        if not isinstance(m, dict):
            raise AppError("invalid_value", "mail")
        stored = platform_settings.mail_stored()
        provider = text(m.get("provider", stored["provider"])).lower()
        if provider not in ("", *platform_settings.MAIL_PROVIDERS):
            raise AppError("invalid_choice", "mail.provider")
        out: Row = {
            "provider": provider,
            "region": text(m.get("region", stored["region"])) or "ca-central-1",
            "access_key_id": text(m.get("accessKeyId", stored["access_key_id"])),
            "host": text(m.get("host", stored["host"])),
            "port": m.get("port", stored["port"]),
            "security": text(m.get("security", stored["security"])).lower(),
            "username": text(m.get("username", stored["username"])),
            "from_address": text(m.get("fromAddress", stored["from_address"])),
            "from_name": text(m.get("fromName", stored["from_name"])) or "PowerERP",
            "secret_access_key_enc": self._secret(
                m.get("secretAccessKey"), stored["secret_access_key_enc"], "mail.secretAccessKey"
            ),
            "password_enc": self._secret(m.get("password"), stored["password_enc"], "mail.password"),
        }
        if provider == "":
            return out  # no platform sender: the mails answer 503 mail_not_configured
        if provider == "ses":
            out["port"] = None
            for api, col in (("region", "region"), ("accessKeyId", "access_key_id")):
                if not out[col]:
                    raise AppError("required", f"mail.{api}")
            if not REGION.fullmatch(out["region"]):  # the SES host is built from it
                raise AppError("invalid_value", "mail.region")
            if not out["secret_access_key_enc"]:
                raise AppError("required", "mail.secretAccessKey")
        else:
            if not out["host"]:
                raise AppError("required", "mail.host")
            if not HOST.fullmatch(out["host"]):
                raise AppError("invalid_value", "mail.host")
            if out["port"] in (None, ""):
                raise AppError("required", "mail.port")
            out["port"] = _int(out["port"], "mail.port", 1, 65535)
            if out["security"] not in platform_settings.MAIL_SECURITY:
                raise AppError("invalid_choice", "mail.security")
        if not out["from_address"]:
            raise AppError("required", "mail.fromAddress")
        if not EMAIL.match(out["from_address"]):
            raise AppError("invalid_value", "mail.fromAddress")
        return out

    @staticmethod
    def _notice_days(value: Any) -> list[int]:
        """The notices before the inactivity purge: a list of at most 5 days ahead (1..3650), e.g. [30, 7]."""
        field = "inactivePurgeNoticeDays"
        if not isinstance(value, list) or len(value) > 5:
            raise AppError("invalid_value", field)
        return [_int(v, field, 1, 3650) for v in value]

    def save(self, p: Row) -> tuple[Row, list[str]]:
        """Write the settings sent (the others are kept). Returns the settings and the names of those changed (for
        the audit event: never a secret)."""
        before = self.get()
        numbers = {api: _int(p[api], api, lo, hi) for api, (_name, lo, hi) in self.NUMBER_FIELDS.items() if api in p}
        site_key = text(p["turnstileSiteKey"])[:200] if "turnstileSiteKey" in p else None
        notices = self._notice_days(p["inactivePurgeNoticeDays"]) if "inactivePurgeNoticeDays" in p else None
        mail = self._mail(p["mail"]) if "mail" in p else None
        for api, value in numbers.items():
            platform_settings.save_number(self.NUMBER_FIELDS[api][0], value)
        if notices is not None:
            platform_settings.save_notice_days(notices)
        if site_key is not None:
            platform_settings.save_site_key(site_key)
        if mail is not None:
            platform_settings.save_mail(mail)
        after = self.get()
        changed = [k for k in after if k != "mail" and after[k] != before[k]]
        changed += [f"mail.{k}" for k in after["mail"] if after["mail"][k] != before["mail"][k]]
        return after, changed


MODULE_CATALOG = [
    {"key": m.key, "nameEn": m.name_en, "nameFr": m.name_fr, "requires": list(MODULE_REQUIRES.get(m.key, ()))}
    for m in MODULES
]
LIMIT_CATALOG = [{"key": k, "default": v} for k, v in LIMITS.items()]
