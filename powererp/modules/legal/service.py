"""The terms of service and the privacy policy (docs/decisions/0038 section 4b, as AgriBridge decision 0007).

A version of a policy is a French and an English text (one policy_versions row each). A draft may be edited; a
published version never is (409 published): a change is a new version. One draft per policy at a time (409
draft_exists; the database holds it too). Publishing needs both texts (French first, Bill 96).

"Current" = the highest published version whose effective date has passed. The first version of a policy may take
effect at once (the default); a later one takes effect after the notice delay of the platform settings
(policy_notice_days, 30: Consumer Protection Act) by default, an earlier day is 422 notice_too_short (detail: the
days), and the account administrators get a notice e-mail (FR / EN, platform sender, after the commit; no sender or
no ERP_PUBLIC_URL: logged and skipped, the publish stands). A day (`YYYY-MM-DD`) is the start of that day in the
platform's time zone (ERP_TIMEZONE).

Texts are sanitized (core/legal_html.py) at publish and again when served; drafts are kept as the operator typed
them (the preview shows them sanitized). `[EFFECTIVE DATE]` is replaced by the effective day at preview and at
publish; any other text in brackets is a placeholder: publish answers 409 placeholders_left (detail: the list)
unless `confirmPlaceholders` is true.

Acceptances (policy_acceptances) are legal evidence: only ever added. pending(user) lists the policies whose
current version is newer than the user's highest accepted one: the gate of every request (powererp/modules/auth
guard: 403 policy_acceptance_required). Nothing published = nothing pending (no gate).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from typing import Any, Protocol

from powererp.core import legal_html
from powererp.core.errors import AppError, NotFound
from powererp.core.values import text

logger = logging.getLogger(__name__)

REQUIRED = ("terms", "privacy")  # every user accepts both (decision 0038 §4b)
LOCALES = ("fr", "en")  # French first (Charter of the French language)
CONTENT_FIELDS = {"fr": "contentFr", "en": "contentEn"}
SOURCES = ("signup", "app", "invite")
PUBLISHED = "published"
DRAFT = "draft"
PRODUCT = "PowerERP"
NAMES = {
    "terms": {"fr": "Conditions d'utilisation", "en": "Terms of service"},
    "privacy": {"fr": "Politique de confidentialité", "en": "Privacy policy"},
}
Row = dict[str, Any]


class PolicyError(AppError):
    """An error whose `detail` is a list or a number (decision 0033): placeholders_left [..], not_current 3."""

    def __init__(self, code: str, field: str | None = None, status: int | None = None, info: Any = None):
        super().__init__(code, field, status)
        self.info = info

    def to_dict(self) -> dict:
        body = super().to_dict()
        body["detail"] = self.info
        return body


class LegalRepo(Protocol):
    def rows(self, policy: str | None = None) -> list[Row]: ...
    def version(self, policy: str, version: int, lock: bool = False) -> list[Row]: ...
    def next_version(self, policy: str) -> int: ...
    def has_version(self, policy: str) -> bool: ...
    def insert(
        self, policy: str, version: int, contents: Mapping[str, str], by: str, if_absent: bool = False
    ) -> None: ...
    def set_contents(self, policy: str, version: int, contents: Mapping[str, str]) -> None: ...
    def delete_draft(self, policy: str, version: int) -> None: ...
    def publish(
        self, policy: str, version: int, contents: Mapping[str, str], effective_at: datetime, by: str, at: datetime
    ) -> None: ...
    def current(self, now: datetime) -> dict[str, Row]: ...
    def outdated(self, user_id: int, now: datetime) -> list[Row]: ...
    def accepted(self, user_id: int, policy: str, version: int) -> bool: ...
    def add_acceptance(self, row: Row) -> None: ...
    def administrators(self, verified_only: bool) -> list[Row]: ...


class Mailer(Protocol):
    def prepare(
        self,
        kind: str,
        to: str | list[str],
        template: str,
        lang: str | None = None,
        values: Mapping[str, Any] | None = None,
        account_id: int | None = None,
        company_id: int | None = None,
    ) -> Any: ...

    def send(self, out: Any) -> None: ...


def iso(value: datetime | None) -> str | None:
    """An instant as ISO 8601 UTC ("2027-03-01T05:00:00Z"), None stays None."""
    if value is None:
        return None
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class LegalHooks:
    """What the service reads from outside (no Flask): the clock, the platform's time zone, the notice delay of the
    platform settings, the online-service mode, the public address of the mailed links, and the mailer."""

    notice_days: Callable[[], int]
    zone: Callable[[], tzinfo]
    saas: Callable[[], bool] = lambda: False
    public_url: Callable[[], str] = lambda: ""
    mailer: Mailer | None = None
    clock: Callable[[], datetime] = lambda: datetime.now(UTC)


class LegalService:
    """Policy versions (the operator), the public texts, the acceptances and the gate."""

    def __init__(self, repo: LegalRepo, hooks: LegalHooks):
        self.repo = repo
        self.hooks = hooks

    # ---------------------------------------------------------------- helpers
    def now(self) -> datetime:
        return self.hooks.clock()

    def _local_day(self, at: datetime) -> date:
        return at.astimezone(self.hooks.zone()).date()

    def _day_start(self, day: date) -> datetime:
        return datetime.combine(day, time(0, 0), tzinfo=self.hooks.zone()).astimezone(UTC)

    @staticmethod
    def _policy(policy: str) -> str:
        if policy not in REQUIRED:
            raise AppError("invalid_choice", "policy")
        return policy

    def _rows_of(self, policy: str, version: int, lock: bool = False) -> dict[str, Row]:
        rows = {r["locale"]: r for r in self.repo.version(self._policy(policy), int(version), lock=lock)}
        if not rows:
            raise NotFound()
        return rows

    @staticmethod
    def _view(policy: str, version: int, rows: Mapping[str, Row]) -> Row:
        first = rows.get("fr") or next(iter(rows.values()))
        return {
            "policy": policy,
            "version": int(version),
            "status": first["status"],
            "contentFr": (rows.get("fr") or {}).get("content", ""),
            "contentEn": (rows.get("en") or {}).get("content", ""),
            "effectiveAt": iso(first.get("effective_at")),
            "createdAt": iso(first.get("created_at")),
            "createdBy": first.get("created_by") or "",
            "publishedAt": iso(first.get("published_at")),
            "publishedBy": first.get("published_by") or "",
        }

    @staticmethod
    def _contents(payload: Mapping[str, Any], partial: bool) -> dict[str, str]:
        """{locale: text} of contentFr / contentEn (a draft may be empty); PUT: only the fields sent."""
        out: dict[str, str] = {}
        for loc, name in CONTENT_FIELDS.items():
            if name not in payload:
                if not partial:
                    out[loc] = ""
                continue
            value = payload[name]
            if value is None:
                value = ""
            if not isinstance(value, str):
                raise AppError("invalid_value", name)
            out[loc] = value
        return out

    def _parse_effective(self, raw: Any) -> datetime | None:
        """effectiveAt: a day YYYY-MM-DD (the start of that day in the platform's zone) or an ISO 8601 instant (a
        naive one is in the platform's zone). None when not sent. 422 invalid_date/effectiveAt."""
        value = text(raw)
        if not value:
            return None
        try:
            if len(value) == 10:
                return self._day_start(date.fromisoformat(value))
            at = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            raise AppError("invalid_date", "effectiveAt") from None
        if at.tzinfo is None:
            at = at.replace(tzinfo=self.hooks.zone())
        return at.astimezone(UTC)

    def _effective(self, policy: str, raw: Any, check: bool) -> tuple[datetime, bool]:
        """(the effective instant, whether a version is published already). The first version: at once by default;
        a later one: the start of the day `policy_notice_days` from today by default, an earlier day 422
        notice_too_short (detail: the days), a day before the latest published version's 422 invalid_date."""
        now = self.now()
        published = [r for r in self.repo.rows(policy) if r["status"] == PUBLISHED]
        later = bool(published)
        days = max(0, int(self.hooks.notice_days()))
        asked = self._parse_effective(raw)
        if asked is None:
            if not later:
                return now, later
            return self._day_start(self._local_day(now) + timedelta(days=days)), later
        if check:
            if self._local_day(asked) < self._local_day(now):
                raise AppError("invalid_date", "effectiveAt")
            if later:
                if self._local_day(asked) < self._local_day(now) + timedelta(days=days):
                    raise AppError("notice_too_short", "effectiveAt", detail=str(days))
                latest = max(r["effective_at"] for r in published if r["effective_at"] is not None)
                if asked < latest:
                    raise AppError("invalid_date", "effectiveAt")
        return asked, later

    # ---------------------------------------------------------------- the operator
    def policies(self) -> list[Row]:
        """GET /api/platform/policies: per policy the current, the scheduled and the draft versions and the history."""
        now = self.now()
        by_policy: dict[str, dict[int, Row]] = {p: {} for p in REQUIRED}
        for r in self.repo.rows():
            if r["locale"] == "fr" and r["policy"] in by_policy:
                by_policy[r["policy"]][int(r["version"])] = r
        out = []
        for policy in REQUIRED:
            versions = sorted(by_policy[policy].items())
            published = [(v, r) for v, r in versions if r["status"] == PUBLISHED]
            in_effect = [(v, r) for v, r in published if r["effective_at"] is not None and r["effective_at"] <= now]
            current = in_effect[-1] if in_effect else None
            future = [(v, r) for v, r in published if (v, r) not in in_effect and (current is None or v > current[0])]
            draft = next((v for v, r in versions if r["status"] == DRAFT), None)
            out.append(
                {
                    "policy": policy,
                    "current": (
                        {"version": current[0], "effectiveAt": iso(current[1]["effective_at"])} if current else None
                    ),
                    "scheduled": (
                        {"version": future[-1][0], "effectiveAt": iso(future[-1][1]["effective_at"])}
                        if future
                        else None
                    ),
                    "draft": {"version": draft} if draft is not None else None,
                    "history": [
                        {
                            "version": v,
                            "publishedAt": iso(r["published_at"]),
                            "publishedBy": r["published_by"] or "",
                            "effectiveAt": iso(r["effective_at"]),
                        }
                        for v, r in published
                    ],
                }
            )
        return out

    def create(self, policy: str, payload: Mapping[str, Any], by: str) -> Row:
        """A new draft (409 draft_exists while the policy has one)."""
        policy = self._policy(policy)
        contents = self._contents(payload, partial=False)
        if any(r["status"] == DRAFT for r in self.repo.rows(policy)):
            raise AppError("draft_exists", status=409)
        version = self.repo.next_version(policy)
        self.repo.insert(policy, version, contents, by)
        return self.get(policy, version)

    def get(self, policy: str, version: int) -> Row:
        return self._view(policy, version, self._rows_of(policy, version))

    def update(self, policy: str, version: int, payload: Mapping[str, Any]) -> Row:
        """A draft's texts (only the fields sent); 409 published."""
        rows = self._rows_of(policy, version, lock=True)
        if any(r["status"] != DRAFT for r in rows.values()):
            raise AppError("published", status=409)
        contents = self._contents(payload, partial=True)
        if contents:
            self.repo.set_contents(policy, int(version), contents)
        return self.get(policy, version)

    def delete(self, policy: str, version: int) -> None:
        rows = self._rows_of(policy, version, lock=True)
        if any(r["status"] != DRAFT for r in rows.values()):
            raise AppError("published", status=409)
        self.repo.delete_draft(policy, int(version))

    def preview(self, policy: str, version: int, payload: Mapping[str, Any]) -> Row:
        """The text of one language as it will be served: [EFFECTIVE DATE] replaced (the day asked, else the
        default of the publish), sanitized; and its placeholders."""
        rows = self._rows_of(policy, version)
        locale = text(payload.get("locale")) or "fr"
        if locale not in LOCALES:
            raise AppError("invalid_choice", "locale")
        row = rows.get(locale) or {}
        first = rows.get("fr") or next(iter(rows.values()))
        if first["status"] == PUBLISHED and first.get("effective_at") is not None:
            at = first["effective_at"]
        else:
            at, _later = self._effective(policy, payload.get("effectiveAt"), check=False)
        content = row.get("content") or ""
        filled = legal_html.with_effective_date(content, self._local_day(at), locale)
        return {"html": legal_html.sanitize(filled), "placeholders": legal_html.placeholders(content)}

    def publish(self, policy: str, version: int, payload: Mapping[str, Any], by: str) -> Row:
        """The draft becomes the published version (both texts needed); the notice mail for a later version."""
        rows = self._rows_of(policy, version, lock=True)
        if any(r["status"] != DRAFT for r in rows.values()):
            raise AppError("published", status=409)
        for loc, name in CONTENT_FIELDS.items():
            if not text((rows.get(loc) or {}).get("content")):
                raise AppError("required", name)
        at, later = self._effective(policy, payload.get("effectiveAt"), check=True)
        left: list[str] = []
        for loc in LOCALES:
            left += [p for p in legal_html.placeholders(rows[loc]["content"]) if p not in left]
        if left and payload.get("confirmPlaceholders") is not True:
            raise PolicyError("placeholders_left", status=409, info=left)
        day = self._local_day(at)
        contents = {
            loc: legal_html.sanitize(legal_html.with_effective_date(rows[loc]["content"], day, loc)) for loc in LOCALES
        }
        self.repo.publish(policy, int(version), contents, at, by, self.now())
        notified = self._notify(policy, int(version), day) if later else 0
        return {**self.get(policy, version), "notified": notified}

    def _notify(self, policy: str, version: int, day: date) -> int:
        """The notice of a new version to every account administrator, each in its language (sent after the commit).
        No sender, no ERP_PUBLIC_URL: logged, nothing sent (the publish stands). Returns the mails queued."""
        mailer = self.hooks.mailer
        base = self.hooks.public_url().strip().rstrip("/")
        if mailer is None or not base:
            logger.warning(
                "PowerERP legal: no notice of %s version %s (no mail sender or ERP_PUBLIC_URL)", policy, version
            )
            return 0
        link = f"{base}/legal/{policy}?version={version}"
        queued = 0
        for admin in self.repo.administrators(verified_only=self.hooks.saas()):
            lang = admin["lang"] if admin["lang"] in LOCALES else "fr"
            values = {
                "product": PRODUCT,
                "policy_name": NAMES[policy][lang],
                "version": version,
                "effective": legal_html.date_text(day, lang),
                "link": link,
            }
            try:
                out = mailer.prepare(
                    "policy_notice", admin["email"], "policy_notice", lang, values, account_id=admin["account_id"]
                )
            except AppError as e:  # no platform sender (503), an address the sender refuses: logged, go on
                logger.warning("PowerERP legal: notice of %s version %s not sent (%s)", policy, version, e.code)
                if e.code == "mail_not_configured":
                    return queued
                continue
            mailer.send(out)
            queued += 1
        return queued

    # ---------------------------------------------------------------- the public texts
    def public(self, policy: str, locale: Any = None, version: Any = None) -> Row:
        """GET /api/legal/<policy>: the current version (or a published one asked), sanitized again; the language
        falls back to French. 404 not_found when nothing is published (or that version is not)."""
        policy = self._policy(policy)
        loc = text(locale).lower()
        loc = loc if loc in LOCALES else "fr"
        raw = text(version)
        if raw:
            try:
                number = int(raw)
            except ValueError:
                raise AppError("invalid_value", "version") from None
        else:
            cur = self.repo.current(self.now()).get(policy)
            if cur is None:
                raise NotFound()
            number = int(cur["version"])
        rows = {r["locale"]: r for r in self.repo.version(policy, number)}
        row = rows.get(loc) or rows.get("fr")
        if row is None or row["status"] != PUBLISHED:
            raise NotFound()
        return {
            "policy": policy,
            "version": number,
            "locale": row["locale"],
            "effectiveAt": iso(row["effective_at"]),
            "content": legal_html.sanitize(row["content"]),
        }

    def current(self) -> dict[str, Row]:
        """policy -> {version, effectiveAt} of the versions in effect (the sign-up shows and checks them)."""
        return {
            p: {"version": int(r["version"]), "effectiveAt": iso(r["effective_at"])}
            for p, r in self.repo.current(self.now()).items()
        }

    def published(self) -> bool:
        """Every required policy has a version in effect (else the sign-up answers 503 policies_not_published)."""
        cur = self.repo.current(self.now())
        return all(p in cur for p in REQUIRED)

    # ---------------------------------------------------------------- acceptances and the gate
    def pending(self, user_id: int) -> list[Row]:
        """GET /api/legal/pending and the gate: [{policy, version, effectiveAt}] the user has to accept ([] = none)."""
        return [
            {"policy": r["policy"], "version": int(r["version"]), "effectiveAt": iso(r["effective_at"])}
            for r in self.repo.outdated(int(user_id), self.now())
        ]

    def accept(self, user_id: int, account_id: int, payload: Mapping[str, Any], ip: str, user_agent: str) -> None:
        """POST /api/legal/accept: the user accepts the current version of a policy (source app). 422
        invalid_choice/policy|locale, invalid_value/version; 409 not_current (detail: the current version)."""
        policy = text(payload.get("policy"))
        if policy not in REQUIRED:
            raise AppError("invalid_choice", "policy")
        locale = text(payload.get("locale")) or "fr"
        if locale not in LOCALES:
            raise AppError("invalid_choice", "locale")
        raw = payload.get("version")
        if isinstance(raw, bool) or not isinstance(raw, int | str) or not text(raw).isdigit():
            raise AppError("invalid_value", "version")
        cur = self.repo.current(self.now()).get(policy)
        if cur is None or int(cur["version"]) != int(raw):
            raise PolicyError("not_current", status=409, info=int(cur["version"]) if cur else None)
        self._add(int(user_id), int(account_id), policy, int(raw), locale, "app", ip, user_agent)

    def _add(
        self, user_id: int, account_id: int, policy: str, version: int, locale: str, source: str, ip: str, ua: str
    ) -> bool:
        if self.repo.accepted(user_id, policy, version):
            return False  # once is enough: the first acceptance is the evidence
        self.repo.add_acceptance(
            {
                "user_id": user_id,
                "account_id": account_id,
                "policy": policy,
                "version": version,
                "locale": locale,
                "accepted_at": self.now(),
                "ip": (ip or "")[:64],
                "user_agent": ua or "",
                "source": source,
            }
        )
        return True

    @staticmethod
    def _accepted_pairs(accepted: Any) -> set[tuple[str, int]]:
        """{(policy, version)} of a list [{policy, version}] sent by a page (anything else: nothing)."""
        pairs: set[tuple[str, int]] = set()
        for item in accepted if isinstance(accepted, list) else []:
            if not isinstance(item, Mapping):
                continue
            policy, raw = text(item.get("policy")), item.get("version")
            if policy in REQUIRED and not isinstance(raw, bool) and text(raw).isdigit():
                pairs.add((policy, int(text(raw))))
        return pairs

    def missing(self, accepted: Any) -> list[Row]:
        """The current versions a sign-up or an invitation did not accept: [{policy, version}] ([] = all accepted;
        nothing published = nothing to accept)."""
        pairs = self._accepted_pairs(accepted)
        cur = self.repo.current(self.now())
        return [
            {"policy": p, "version": int(cur[p]["version"])}
            for p in REQUIRED
            if p in cur and (p, int(cur[p]["version"])) not in pairs
        ]

    def record(
        self,
        user_id: int,
        account_id: int,
        accepted: Any,
        locale: str,
        source: str,
        ip: str,
        user_agent: str,
    ) -> int:
        """The acceptances of a sign-up or an invitation (source signup / invite): one row per published version
        accepted (a version not published is ignored). Returns the rows added."""
        if source not in SOURCES:
            raise ValueError(source)
        loc = locale if locale in LOCALES else "fr"
        added = 0
        for policy, version in sorted(self._accepted_pairs(accepted)):
            rows = self.repo.version(policy, version)
            if not rows or any(r["status"] != PUBLISHED for r in rows):
                continue
            added += self._add(int(user_id), int(account_id), policy, version, loc, source, ip, user_agent)
        return added

    # ---------------------------------------------------------------- start-up
    def seed(self, texts: Mapping[tuple[str, str], str], by: str = "system") -> list[str]:
        """The draft texts (powererp/seed/legal) as version 1, draft, of each policy that has no version yet (never
        over an existing row; never published here). Returns the policies loaded."""
        loaded = []
        for policy in REQUIRED:
            if self.repo.has_version(policy):
                continue
            self.repo.insert(policy, 1, {loc: texts.get((policy, loc), "") for loc in LOCALES}, by, if_absent=True)
            loaded.append(policy)
        return loaded
