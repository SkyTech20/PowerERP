"""The usage meters and the count limits of a company (docs/decisions/0040 §6): container "usage".

Document meters (quotes, invoices), only where the plan sets a quota (Free):
    usage.consume(company_id, "invoices", request_id)    in the transaction of the business write; 409 quota_exhausted
AI runs (two steps, for Maestro):
    usage.reserve(company_id, "ai_runs", request_id)     a unit reserved (409 quota_exhausted when none is left)
    usage.finalize(company_id, "ai_runs", request_id, result_ref)   the unit is used (a usable result is stored)
    usage.release(company_id, "ai_runs", request_id)     the unit comes back (error, refusal, timeout)
    usage.release_stale()                                the job: reservations older than 15 minutes come back
Count limits (not meters):
    usage.check_limit(company_id, "contacts", adding)    409 limit_reached/contacts over the plan's limit.contacts
    usage.register_counter("contacts", fn)               what a module adds to the count (sales, crm)
Packs (paid plans; the purchase is billing's): usage.open_pack(company_id, purchase_id, runs).
Reads: usage.summary(company_id) (the usage part of the capabilities), usage.account_usage(...) (GET /api/account/usage).

Rules:
- The request id is unique per company and meter: a replay of a consumed request charges nothing and answers the
  stored result (result_ref); a released one can be reserved again.
- A unit is taken by one conditional UPDATE (used + reserved < allowance), never by counting documents: two requests
  for the last unit, one wins, the other gets 409; the CHECK of the table keeps the balance from going negative.
- Buckets: included (free / paid / trial) first, then packs (oldest first). They are created on first use of a period.
  Periods: Free = the calendar month in the company's time zone; paid = the monthly anniversary of billing_anchor
  (also on annual plans); trial = the trial's own period (30 runs in total, a bucket of its own: the Free buckets of
  the month are kept). An upgrade in the period carries the units used over (Team 80 used -> Business 500 - 80 = 420
  left); a pack lasts until the reset date of the included bucket it was bought in.
- At 80% of the meter's allowance (included + packs) the event `usage.warning` is written in the outbox, once, when a
  unit crosses it; the screens read `warning` of the summary (the in-app flag).
- ERP_TENANCY=single: nothing is metered or limited (every call returns at once).
- The plan's numbers (allowances, limit.contacts) are the capability service's (powererp/core/capabilities.py, the
  one decision of 0040 §7); this service is its QuotaMeter (state, ensure_available) and its "contacts" counter
  (registered in modules/usage/__init__.py).
"""

from __future__ import annotations

import logging
import math
import os
from calendar import monthrange
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from zoneinfo import ZoneInfo

from powererp import config
from powererp.core import capabilities, clock, outbox
from powererp.core.errors import AppError
from powererp.core.values import DEFAULT_TIMEZONE, _zone

from .repository import LiveTier, UsageRepository

logger = logging.getLogger(__name__)

METERS = ("quotes", "invoices", "ai_runs")
DOCUMENT_METERS = ("quotes", "invoices")
QUOTA_KEYS = {"quotes": "quota.quotes_month", "invoices": "quota.invoices_month", "ai_runs": "quota.ai_runs_month"}
TRIAL_RUNS_KEY = "trial.ai_runs_total"
LIMIT_KEYS = {"contacts": "limit.contacts"}
UNLIMITED = -1
WARNING_SHARE = 0.8
STALE_AFTER = timedelta(minutes=15)
WARNING_EVENT = "usage.warning"
CARRIED = ("free", "paid")  # an upgrade carries the units used of these over (never a trial's)


# ---------------------------------------------------------------- periods (pure)


def month_period(at: datetime, tz: ZoneInfo) -> tuple[datetime, datetime]:
    """The calendar month of `at` in the time zone `tz`, as UTC instants [start, end)."""
    local = at.astimezone(tz)
    start = datetime(local.year, local.month, 1, tzinfo=tz)
    year, month = (local.year + 1, 1) if local.month == 12 else (local.year, local.month + 1)
    return start.astimezone(UTC), datetime(year, month, 1, tzinfo=tz).astimezone(UTC)


def add_months(anchor: datetime, months: int) -> datetime:
    """`anchor` moved by whole months, its day kept (the last day of a shorter month: Jan 31 -> Feb 28)."""
    index = anchor.month - 1 + months
    year, month = anchor.year + index // 12, index % 12 + 1
    return anchor.replace(year=year, month=month, day=min(anchor.day, monthrange(year, month)[1]))


def anniversary_period(at: datetime, anchor: datetime) -> tuple[datetime, datetime]:
    """The monthly period of the billing anchor that holds `at` [start, end), in UTC."""
    at, anchor = at.astimezone(UTC), anchor.astimezone(UTC)
    n = (at.year - anchor.year) * 12 + (at.month - anchor.month)
    while add_months(anchor, n) > at:
        n -= 1
    while add_months(anchor, n + 1) <= at:
        n += 1
    return add_months(anchor, n), add_months(anchor, n + 1)


def crosses_warning(allowance: int, before: int, after: int) -> bool:
    """A unit took the meter from under 80% of its allowance to 80% or more."""
    if allowance <= 0:
        return False
    threshold = math.ceil(allowance * WARNING_SHARE)
    return before < threshold <= after


def is_warning(allowance: int, taken: int) -> bool:
    return allowance > 0 and taken >= math.ceil(allowance * WARNING_SHARE)


def _iso(at: datetime | None) -> str | None:
    return at.astimezone(UTC).isoformat().replace("+00:00", "Z") if at is not None else None


class UsageService:
    def __init__(
        self,
        repo: UsageRepository,
        publish: Callable[..., int] = outbox.publish,
        enabled: Callable[[], bool] = config.is_saas,
    ) -> None:
        self.repo = repo
        self.publish = publish
        self.enabled = enabled
        self.counters: dict[str, list[Callable[[], int]]] = {}

    # ------------------------------------------------------------ the plan of the period
    def _tz(self, company_id: int) -> ZoneInfo:
        return _zone(self.repo.company_timezone(company_id) or os.environ.get("ERP_TIMEZONE") or DEFAULT_TIMEZONE)

    @staticmethod
    def allowance_of(tier: LiveTier, meter: str) -> int | None:
        """The allowance of the meter in this tier: a number, or None (not metered: unlimited, or a document meter the
        plan sets no quota for). An AI meter the plan does not set is 0 (no run included)."""
        key = QUOTA_KEYS[meter]
        if tier.kind == "trial" and meter == "ai_runs" and TRIAL_RUNS_KEY in tier.features:
            key = TRIAL_RUNS_KEY
        value = tier.features.get(key)
        if value is None:
            return 0 if meter == "ai_runs" else None
        return None if value == UNLIMITED else max(0, int(value))

    @staticmethod
    def _values(company_id: int, tier: LiveTier | None = None) -> Mapping[str, int | None] | None:
        """The feature values of the company's live tier as the capability service reads them (None: no live tier;
        `tier`'s own when the capability service sees another row)."""
        caps = capabilities.of_company(company_id)
        if caps.tier is None or (tier is not None and caps.tier.subscription_id != tier.id):
            return tier.features if tier is not None else None
        return caps.tier.values

    def _period(self, company_id: int, tier: LiveTier, now: datetime) -> tuple[str, datetime, datetime]:
        """(source, start, end) of the included bucket of the tier at `now`."""
        if tier.kind == "trial":
            end = tier.period_end or (tier.period_start + timedelta(days=30))
            return "trial", tier.period_start, end
        if tier.source == "free":
            start, end = month_period(now, self._tz(company_id))
            return "free", start, end
        start, end = anniversary_period(now, tier.billing_anchor or tier.period_start)
        return "paid", start, end

    def _included(self, company_id: int, meter: str, now: datetime) -> tuple[dict[str, Any] | None, bool]:
        """The included bucket of the meter for the period of `now`, made on first use (with the units used carried
        over from the other included buckets of the moment: an upgrade). (None, False): not metered;
        (None, True): no live tier (nothing included)."""
        tier = self.repo.live_tier(company_id)
        if tier is None:
            return None, meter == "ai_runs"  # no live tier: no document quota; runs only from packs
        allowance = self.allowance_of(replace(tier, features=dict(self._values(company_id, tier) or {})), meter)
        if allowance is None:
            return None, False
        source, start, end = self._period(company_id, tier, now)
        bucket = self.repo.included_bucket(company_id, meter, source, start)
        if bucket is None:
            carried = 0
            if source in CARRIED:
                carried = sum(
                    b["used"]
                    for b in self.repo.covering(company_id, meter, now, CARRIED)
                    if (b["source"], b["period_start"]) != (source, start)
                )
            self.repo.add_bucket(company_id, meter, source, start, end, allowance, used=min(carried, allowance))
            bucket = self.repo.included_bucket(company_id, meter, source, start)
        elif bucket["allowance"] != allowance or bucket["period_end"] != end:
            self.repo.set_allowance(company_id, bucket["id"], allowance, end, now)
            bucket = self.repo.included_bucket(company_id, meter, source, start)
        return bucket, True

    def _buckets(self, company_id: int, meter: str, now: datetime) -> tuple[list[dict[str, Any]], bool]:
        """The buckets the meter takes from, in order (included, then packs oldest first); False: not metered."""
        included, metered = self._included(company_id, meter, now)
        if not metered:
            return [], False
        return ([included] if included is not None else []) + self.repo.packs(company_id, meter, now), True

    def upgrade_plans(self, company_id: int, key: str, needed: int) -> list[str]:
        """The cheapest tier above the company's that gives at least `needed` of the quota / limit `key` (the
        upgrade guidance of the 409 answers: detail.plans); [] when none does. A tier that does not set a document
        quota or a count limit has none (unlimited); one that does not set the AI runs has none included."""
        tier = self.repo.live_tier(company_id)
        rank = tier.rank if tier is not None and tier.rank is not None else -1
        for code, has, value in self.repo.higher_tiers(rank, key):
            unlimited = (not has or value is None) and key != QUOTA_KEYS["ai_runs"]
            if unlimited or value == UNLIMITED or (value is not None and value >= needed):
                return [code]
        return []

    def _exhausted(self, company_id: int, meter: str, buckets: list[dict[str, Any]]) -> AppError:
        limit = sum(b["allowance"] for b in buckets)
        used = sum(b["used"] + b["reserved"] for b in buckets)
        resets = next((b["period_end"] for b in buckets if b["source"] != "pack"), None)
        detail = {
            "meter": meter,
            "limit": limit,
            "used": used,
            "resetsAt": _iso(resets),
            "plans": self.upgrade_plans(company_id, QUOTA_KEYS[meter], used + 1),
        }
        return AppError("quota_exhausted", meter, status=409, detail=cast(Any, detail))

    def _take(
        self, company_id: int, meter: str, field: str, now: datetime
    ) -> tuple[dict[str, Any] | None, bool, list[dict[str, Any]]]:
        """One unit of `field` from the first bucket that has one: (bucket, metered, buckets)."""
        buckets, metered = self._buckets(company_id, meter, now)
        if not metered:
            return None, False, buckets
        for b in buckets:
            if self.repo.take(company_id, b["id"], field, now) is not None:
                return b, True, buckets
        raise self._exhausted(company_id, meter, [self.repo.bucket(company_id, b["id"]) or b for b in buckets])

    def _warn(self, company_id: int, meter: str, buckets: list[dict[str, Any]]) -> None:
        """The outbox event once a unit takes the meter to 80% of its allowance (included + packs)."""
        now_buckets = [self.repo.bucket(company_id, b["id"]) or b for b in buckets]
        allowance = sum(b["allowance"] for b in now_buckets)
        taken = sum(b["used"] + b["reserved"] for b in now_buckets)
        if not crosses_warning(allowance, taken - 1, taken):
            return
        resets = next((b["period_end"] for b in now_buckets if b["source"] != "pack"), None)
        self.publish(
            WARNING_EVENT,
            {
                "meter": meter,
                "allowance": str(allowance),
                "used": str(taken),
                "remaining": str(max(0, allowance - taken)),
                "resetsAt": _iso(resets),
            },
            company_id=company_id,
        )

    @staticmethod
    def _check_meter(meter: str, allowed: tuple[str, ...] = METERS) -> None:
        if meter not in allowed:
            raise ValueError(f"usage: unknown meter {meter!r}")

    @staticmethod
    def _check_request(request_id: str) -> str:
        rid = str(request_id or "").strip()
        if not rid or len(rid) > 128:
            raise AppError("invalid_value", "requestId")
        return rid

    # ------------------------------------------------------------ document meters
    def consume(
        self,
        company_id: int,
        meter: str,
        request_id: str,
        *,
        ref_type: str = "",
        ref_id: str = "",
        user_id: int | None = None,
    ) -> dict[str, Any] | None:
        """One unit of a document meter (quotes: a quote root at its first save; invoices: at issue), in the
        caller's transaction: a rollback of the document gives it back. None when nothing is metered (single
        tenancy, no quota in the plan); {"charged": False} for a request id already consumed; 409 quota_exhausted
        (detail = {meter, limit, used, resetsAt}) when the meter is exhausted."""
        self._check_meter(meter, DOCUMENT_METERS)
        if not self.enabled():
            return None
        rid = self._check_request(request_id)
        now = clock.utcnow()
        known = self.repo.event(company_id, meter, rid)
        if known is not None and known["state"] == "consumed":
            return {"charged": False, "bucketId": known["bucket_id"]}
        bucket, metered, buckets = self._take(company_id, meter, "used", now)
        if not metered or bucket is None:
            return None
        if known is None:
            self.repo.add_event(company_id, meter, rid, bucket["id"], "consumed", now, ref_type, ref_id, user_id)
        else:
            self.repo.set_event(company_id, known["id"], bucket_id=bucket["id"], state="consumed", finalized_at=now)
        self._warn(company_id, meter, buckets)
        return {"charged": True, "bucketId": bucket["id"]}

    # ------------------------------------------------------------ AI runs: reserve / finalize / release
    def reserve(
        self,
        company_id: int,
        meter: str,
        request_id: str,
        *,
        ref_type: str = "",
        ref_id: str = "",
        user_id: int | None = None,
    ) -> dict[str, Any]:
        """Reserve one unit for a request. Answers {"requestId", "state", "charged", "resultRef", "metered"}:
        state consumed (a replay: nothing is charged, result_ref is the stored result), reserved (new, or already
        reserved by this request id). 409 quota_exhausted when no bucket has a unit left."""
        self._check_meter(meter)
        rid = self._check_request(request_id)
        if not self.enabled():
            return {"requestId": rid, "state": "reserved", "charged": False, "resultRef": "", "metered": False}
        now = clock.utcnow()
        known = self.repo.event(company_id, meter, rid, lock=True)
        if known is not None and known["state"] in ("consumed", "reserved"):
            return {
                "requestId": rid,
                "state": known["state"],
                "charged": False,
                "resultRef": known["result_ref"],
                "metered": True,
            }
        bucket, metered, buckets = self._take(company_id, meter, "reserved", now)
        if not metered or bucket is None:
            return {"requestId": rid, "state": "reserved", "charged": False, "resultRef": "", "metered": False}
        if known is None:
            self.repo.add_event(company_id, meter, rid, bucket["id"], "reserved", now, ref_type, ref_id, user_id)
        else:  # released before: reserved again
            self.repo.set_event(
                company_id, known["id"], bucket_id=bucket["id"], state="reserved", reserved_at=now, finalized_at=None
            )
        self._warn(company_id, meter, buckets)
        return {"requestId": rid, "state": "reserved", "charged": True, "resultRef": "", "metered": True}

    def finalize(self, company_id: int, meter: str, request_id: str, result_ref: str = "") -> dict[str, Any]:
        """The reserved unit is used (a usable result is stored, `result_ref` names it). A replay answers the stored
        state; 409 not_reserved when the request id has no reservation (never reserved, or released)."""
        self._check_meter(meter)
        rid = self._check_request(request_id)
        if not self.enabled():
            return {"requestId": rid, "state": "consumed", "resultRef": result_ref, "metered": False}
        now = clock.utcnow()
        known = self.repo.event(company_id, meter, rid, lock=True)
        if known is None or known["state"] == "released":
            raise AppError("not_reserved", "requestId", status=409)
        if known["state"] == "reserved":
            self.repo.settle(company_id, known["bucket_id"], True, now)
            self.repo.set_event(
                company_id, known["id"], state="consumed", finalized_at=now, result_ref=str(result_ref or "")[:255]
            )
            known = self.repo.event(company_id, meter, rid) or known
        return {"requestId": rid, "state": "consumed", "resultRef": known["result_ref"], "metered": True}

    def release(self, company_id: int, meter: str, request_id: str) -> dict[str, Any]:
        """The reserved unit comes back (an error, a refusal, a timeout). A consumed request stays consumed; an unknown
        or released one answers released."""
        self._check_meter(meter)
        rid = self._check_request(request_id)
        if not self.enabled():
            return {"requestId": rid, "state": "released", "metered": False}
        now = clock.utcnow()
        known = self.repo.event(company_id, meter, rid, lock=True)
        if known is None:
            return {"requestId": rid, "state": "released", "metered": True}
        if known["state"] == "reserved":
            self.repo.settle(company_id, known["bucket_id"], False, now)
            self.repo.set_event(company_id, known["id"], state="released", finalized_at=now)
            return {"requestId": rid, "state": "released", "metered": True}
        return {"requestId": rid, "state": known["state"], "metered": True}

    def release_stale(self, older_than: timedelta = STALE_AFTER) -> int:
        """The job: the reservations older than `older_than` (every company) come back; each one is logged."""
        from powererp.core import tenant

        count = 0
        for company_id, meter, rid in self.repo.stale_events(clock.utcnow() - older_than):
            with tenant.use(company_id):
                if self.release(company_id, meter, rid)["state"] == "released":
                    count += 1
                    logger.warning("usage: stale reservation released (company %s, %s, %s)", company_id, meter, rid)
        return count

    # ------------------------------------------------------------ packs
    def open_pack(self, company_id: int, purchase_id: int, runs: int = 100, meter: str = "ai_runs") -> dict[str, Any]:
        """The bucket of a paid run pack (billing calls it when the purchase is paid): `runs` units until the reset
        date of the included bucket of now. Once per purchase (a replay answers the same bucket)."""
        self._check_meter(meter)
        known = self.repo.pack_of(company_id, purchase_id)
        if known is not None:
            return known
        now = clock.utcnow()
        included, _metered = self._included(company_id, meter, now)
        end = included["period_end"] if included is not None else now + timedelta(days=30)
        self.repo.add_bucket(company_id, meter, "pack", now, end, runs, purchase_id=purchase_id)
        return cast(dict[str, Any], self.repo.pack_of(company_id, purchase_id))

    # ------------------------------------------------------------ the QuotaMeter of the capability service
    def state(self, company_id: int, meter: str, allowance: int | None) -> capabilities.MeterState | None:
        """The current period of the meter as it is (nothing is created: a read of GET /api/account/capabilities);
        None when nothing is metered yet."""
        if not self.enabled() or meter not in METERS:
            return None
        now = clock.utcnow()
        tier = self.repo.live_tier(company_id)
        included = None
        resets: datetime | None = None
        if tier is not None:
            source, start, resets = self._period(company_id, tier, now)
            included = self.repo.included_bucket(company_id, meter, source, start)
        packs = self.repo.packs(company_id, meter, now)
        if included is None and not packs:
            return None
        return capabilities.MeterState(
            used=int(included["used"]) if included else 0,
            reserved=int(included["reserved"]) if included else 0,
            resets_at=included["period_end"] if included else resets,
            packs=tuple(
                {"allowance": b["allowance"], "used": b["used"], "expiresAt": _iso(b["period_end"])} for b in packs
            ),
            extra=sum(max(0, b["allowance"] - b["used"] - b["reserved"]) for b in packs),
        )

    def ensure_available(self, company_id: int, meter: str, allowance: int, quantity: int = 1) -> None:
        """The pre-check of capabilities.check(..., quota): 409 quota_exhausted when `quantity` more units cannot be
        taken now (the atomic take stays in consume / reserve)."""
        st = self.state(company_id, meter, allowance)
        if st is None:
            return
        left = max(0, allowance - st.used - st.reserved) + st.extra
        if left < quantity:
            raise capabilities.quota_exhausted(meter, allowance, st.used + st.reserved, st.resets_at)

    # ------------------------------------------------------------ count limits
    def register_counter(self, limit: str, counter: Callable[[], int]) -> None:
        """What a module adds to a count limit (contacts: the active contacts of the customers, the open leads
        with no customer). The counters read the tenant's company."""
        if limit not in LIMIT_KEYS:
            raise ValueError(f"usage: unknown limit {limit!r}")
        self.counters.setdefault(limit, []).append(counter)

    def limit_of(self, company_id: int, limit: str) -> int | None:
        """The plan's count limit (None: unlimited, and always in single tenancy)."""
        if not self.enabled():
            return None
        values = self._values(company_id)
        if values is None or LIMIT_KEYS[limit] not in values:
            return None
        return capabilities.limit(company_id, limit)

    def used_of(self, limit: str) -> int:
        return sum(int(fn()) for fn in self.counters.get(limit, []))

    def check_limit(self, company_id: int, limit: str, adding: int = 1) -> None:
        """Before creating or reactivating `adding` units of a count limit: 409 limit_reached (field = the limit,
        detail = {limit, used}) when they would go over it. Locks the company row first (two creations at once
        cannot both pass). Nothing in single tenancy, nor when nothing is added."""
        if adding <= 0:
            return
        value = self.limit_of(company_id, limit)
        if value is None:
            return
        self.repo.lock_company(company_id)
        used = self.used_of(limit)
        if used + adding > value:
            plans = self.upgrade_plans(company_id, LIMIT_KEYS[limit], used + adding)
            detail = {"limit": value, "used": used, "plans": plans}
            raise AppError("limit_reached", limit, status=409, detail=cast(Any, detail))

    def lock_limit(self, company_id: int, limit: str) -> None:
        """The lock of check_limit alone, for a caller that takes another lock before it can ask (the code sequence of
        a customer): the company's row comes first everywhere, or two requests dead lock. Nothing without a limit."""
        if self.limit_of(company_id, limit) is not None:
            self.repo.lock_company(company_id)

    # ------------------------------------------------------------ reads
    def _meter_view(self, buckets: list[dict[str, Any]], with_packs: bool) -> dict[str, Any]:
        included = [b for b in buckets if b["source"] != "pack"]
        packs = [b for b in buckets if b["source"] == "pack"]
        allowance = sum(b["allowance"] for b in buckets)
        used = sum(b["used"] for b in buckets)
        reserved = sum(b["reserved"] for b in buckets)
        out: dict[str, Any] = {
            "allowance": allowance,
            "used": used,
            "reserved": reserved,
            "remaining": max(0, allowance - used - reserved),
            "resetsAt": _iso(included[0]["period_end"]) if included else None,
            "warning": is_warning(allowance, used + reserved),
        }
        if with_packs:
            out["packs"] = [
                {
                    "allowance": b["allowance"],
                    "used": b["used"],
                    "reserved": b["reserved"],
                    "expiresAt": _iso(b["period_end"]),
                }
                for b in packs
            ]
        return out

    def summary(self, company_id: int) -> dict[str, Any]:
        """{meter: {allowance, used, reserved, remaining, resetsAt, warning(, packs)}} of the metered meters of the
        company now ({} in single tenancy; a meter the plan does not meter is left out). Makes the buckets of the
        period on first read (the reads of the screens see the same numbers as the next consume)."""
        if not self.enabled():
            return {}
        now = clock.utcnow()
        out: dict[str, Any] = {}
        for meter in METERS:
            buckets, metered = self._buckets(company_id, meter, now)
            if metered:
                out[meter] = self._meter_view(buckets, meter == "ai_runs")
        return out

    def limits(self, company_id: int) -> dict[str, Any]:
        """{limit: {"limit", "used"}} of the count limits the plan sets."""
        out: dict[str, Any] = {}
        for limit in LIMIT_KEYS:
            value = self.limit_of(company_id, limit)
            if value is not None:
                out[limit] = {"limit": value, "used": self.used_of(limit)}
        return out

    def account_usage(self, company_id: int, meter: str = "", page: int = 1, size: int = 25) -> dict[str, Any]:
        """GET /api/account/usage: the summary, the count limits, the buckets of now and the events (newest first,
        one page) of the company, of one meter when asked. 422 invalid_choice/meter."""
        if meter and meter not in METERS:
            raise AppError("invalid_choice", "meter")
        page, size = max(1, page), min(max(1, size), 500)
        usage = self.summary(company_id)
        if not self.enabled():
            return {"usage": {}, "limits": {}, "buckets": [], "events": [], "total": 0, "page": page, "size": size}
        now = clock.utcnow()
        buckets = []
        for m in (meter,) if meter else METERS:
            for b in self._buckets(company_id, m, now)[0]:
                buckets.append(
                    {
                        "meter": b["meter"],
                        "source": b["source"],
                        "periodStart": _iso(b["period_start"]),
                        "periodEnd": _iso(b["period_end"]),
                        "allowance": b["allowance"],
                        "used": b["used"],
                        "reserved": b["reserved"],
                    }
                )
        total, events = self.repo.events(company_id, meter or None, page, size)
        return {
            "usage": {k: v for k, v in usage.items() if not meter or k == meter},
            "limits": self.limits(company_id),
            "buckets": buckets,
            "events": [
                {
                    "meter": e["meter"],
                    "requestId": e["request_id"],
                    "state": e["state"],
                    "refType": e["ref_type"],
                    "refId": e["ref_id"],
                    "at": _iso(e["finalized_at"] or e["reserved_at"]),
                }
                for e in events
            ],
            "total": total,
            "page": page,
            "size": size,
        }
