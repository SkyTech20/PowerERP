"""Quebec Law 25 (item 9 of the SCOR / ISO plan): the personal information the ERP keeps, a person's file,
its export and its anonymization, the retention rule and the privacy policy.

The persons the ERP knows (kind:ref):
- user:<id>        a user of the ERP (Administration > Users): name, e-mail, user name, and where the user name was
                   written (documents released / posted / signed, history, audit log with the IP address);
- former:<name>    a user name still written in the documents or the audit log, whose user was deleted (never the
                   name of a user that exists: that is user:<id>; never the names the ERP writes itself, RESERVED);
- contact:<id>     a contact of a customer (name, title, phone, e-mail);
- shipto:<id>      the contact of a ship-to address of a customer (name, phone);
- warehouse:<id>   the manager of a warehouse (name, phone, e-mail);
- lead:<no>        the prospect of a CRM lead or opportunity, by its number, in the caller's company (leads.py).
The companies (customers, suppliers) are businesses, not persons: they are not in this list.

Anonymize (Law 25 s. 23: destroy or anonymize once the purpose is over) cannot be undone:
- a user (inactive first, never oneself): the user name becomes anon-<id> everywhere it is written, the name
  "Anonymized", the e-mail and the IP addresses of the audit log are emptied, the password can no longer be used;
- a contact is removed from the customer; a ship-to contact and a warehouse manager are emptied;
- a prospect: its fields, its texts and their copies (leads.py); its figures, status and dates stay;
- a user name is also replaced where the CRM keeps it in a text or a JSON (_user_texts);
- in what the audit log kept of the changes, the person's e-mail and phone are replaced when no other live record holds
  them, and their name only in a field that holds a person, with that e-mail or phone or in an event of the person's own
  record (matching.py, docs/decisions/0045): never in a path, a record or a code, where "Sales" is another record.
The documents (invoices, orders, lots) stay: only who did them is no longer a person.

A person's file (and its export, Law 25 s. 27) has the audit events of the person: the ones the user did, and the
ones whose record or one of whose values sent is exactly the person's name, e-mail or phone (a text search is only
the first filter: "Jo Smith" does not find the events of "Jo Smithson"). docs/decisions/0014.

Per account (docs/decisions/0038 §3): every read and change is limited to the caller's account (_owned): its users,
the rows of its companies (a child table through its parent), its audit rows (in single tenancy also those without
an account, the refused logins, as the audit screen reads them). The policy (person in charge, hosting, retention) is
the account's own: one setting per account in SaaS (policy_key), the one "privacy.policy" in single tenancy. The policy texts' authors (policy_versions) are the
platform's operators: only the platform's own account sees them.

As the owner of the tables (docs/decisions/0038 §2, row-level security): search, file, export, anonymize, due and
apply_retention run in database.owner_session(). The person's data is in every company of the account (the
application role sees one company at a time) and the anonymization updates audit_log (the application role may
not). The account filter above is then the only limit, so every statement keeps it. With ERP_OWNER_DATABASE_URL
that work is its own transaction, committed at the end of the call; without it (a single-client deployment that
connects as the owner) it is the request's, as before.
"""

from __future__ import annotations

import html
import io
import json
import secrets
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime, timedelta
from functools import cache, wraps
from typing import Any, TypeVar

from sqlalchemy import text as sql

from powererp import config, database
from powererp.core import clock, tenant
from powererp.core.errors import AppError, NotFound
from powererp.core.security import RESERVED_USERNAMES, reserved_username
from powererp.core.spreadsheet import row as sheet_row
from powererp.core.values import text

from .leads import SEARCH_LIMIT, LeadPersons
from .matching import ANON, Person, name_sql, phone_sql, phones_near, phones_sql, plain, word_sql

Row = dict[str, Any]
KINDS = ("user", "former", "contact", "shipto", "warehouse", "lead")
ANON_NAME = ANON
ANON_PREFIX = "anon-"
POLICY_KEY = "privacy.policy"
POLICY_FIELDS = ("cOfficerName", "cOfficerTitle", "cOfficerEmail", "cHosting", "cRegion", "iRetentionMonths")
DEFAULT_RETENTION = 24  # months
AUDIT_JSON = ("details", "before", "after")
# the table of the record of each kind of person (a user is not limited by what the others hold: 0014)
RECORDS = {
    "contact": "customers_contacts",
    "shipto": "customers_addresses",
    "warehouse": "warehouses",
    "lead": "crm_leads",
}
# where a person can still be read after the anonymization (_left)
LEFT_TABLES = (
    "crm_leads",
    "record_messages",
    "activities",
    "customers",
    "customers_contacts",
    "customers_addresses",
    "warehouses",
    "users",
    "import_rows",
    "saved_views",
    "sales_quotes",
    "sales_quote_revisions",
    "sales_quote_links",
    "sales_quote_events",
    "sales_invoices",
    "purchase_orders",
    "receptions",
    "stock_movements",
    "production_orders",
    "production_orders_history",
    "nonconformances",
    "nonconformances_history",
    "branches",
    "company_profile",
    "audit_log",
)
MAX_EVENTS = 50000  # audit events in an export
# the user names the ERP writes itself (start-up, API key calls): not persons, never a former user
RESERVED = RESERVED_USERNAMES  # plus every "agent:<name>": reserved_username()

# Every column where the ERP writes the user name of who did something (tests/test_privacy.py checks that a new
# table with such a column is added here).
USER_COLUMNS: tuple[tuple[str, str], ...] = (
    ("audit_log", "username"),
    ("account_exports", "requested_by"),
    ("account_subscriptions", "created_by"),
    ("agent_keys", "created_by"),
    ("agent_keys", "revoked_by"),
    ("company_mail_settings", "updated_by"),
    # CRM (0039 §7, 0045 C9)
    ("activities", "assigned_user"),
    ("activities", "created_by"),
    ("activities", "done_by"),
    ("activity_types", "default_user"),
    ("crm_assign_cursors", "last_user"),  # the round robin of a team (0043 §2)
    ("crm_leads", "salesperson"),
    ("crm_leads", "created_by"),
    ("crm_leads", "closed_by"),
    ("crm_teams", "leader"),
    ("crm_teams_members", "user"),
    ("customers", "salesperson"),
    ("record_messages", "author_user"),
    ("record_message_changes", "old_value"),  # only the changes of a user field (ROWS)
    ("record_message_changes", "new_value"),
    # CRM import and duplicates (0041 §2.4, W2 task A): who uploaded an import, who decided a pair
    ("import_jobs", "created_by"),
    ("crm_duplicate_candidates", "decided_by"),
    ("saved_views", "created_by"),  # wave W2 task B
    ("crm_settings", "updated_by"),  # the CRM automation settings (wave W2 task C)
    ("role_history", "username"),
    ("lot_status", "user"),
    ("lot_status_history", "user"),
    ("nonconformances", "user"),
    ("nonconformances", "closed_by"),
    ("nonconformances_history", "user"),
    ("policy_versions", "created_by"),
    ("policy_versions", "published_by"),
    ("production_orders", "user"),
    ("production_orders", "released_by"),
    ("production_orders", "completed_by"),
    ("production_orders", "closed_by"),
    ("production_orders_history", "user"),
    ("production_orders_issues", "user"),
    ("production_orders_outputs", "user"),
    ("production_orders_records", "user"),
    ("production_orders_records", "second_user"),
    ("purchase_price_variances", "user"),
    ("receptions", "received_by"),
    ("receptions", "stock_posted_by"),
    ("recipes", "submitted_by"),
    ("recipes", "approved_by"),
    ("recipes_history", "user"),
    ("sales_invoices", "user"),
    ("sales_invoices", "posted_by"),
    # quotes 09A (wave W3): who created, approved and sent a quote; the evidence files; the sales settings
    ("record_attachments", "created_by"),
    ("sales_quotes", "created_by"),
    ("sales_quotes", "salesperson"),
    ("sales_quote_events", "actor"),  # only the events of a user (ROWS): else a recipient's e-mail
    ("sales_quote_revisions", "created_by"),
    ("sales_quote_revisions", "approved_by"),
    ("sales_quote_revisions", "sent_by"),
    ("sales_settings", "updated_by"),
    ("stock_counts", "user"),
    ("stock_movements", "user"),
    ("subscription_events", "by"),
)
# The rows of a table whose column is a user name, when not all of them are
ROWS = {
    "record_message_changes": "record_message_changes.field = 'cSalesperson'",
    "sales_quote_events": "sales_quote_events.actor_kind = 'user'",
}
# The keys that hold a user name in the JSON of the CRM: (table, column) (_user_texts)
USER_JSON = (("crm_settings", "assignment"), ("saved_views", "filters"), ("outbox_events", "payload"))
USER_KEYS = frozenset({"cUser", "user", "salesperson", "cSalesperson"})
# The record each document table shows in the person's file (its number / code)
DOC_KEYS = {
    "account_exports": "id::text",
    "account_subscriptions": "plan_code",
    "agent_keys": "name",
    "company_mail_settings": "company_id::text",
    "activities": "res_model || ' ' || res_id::text",
    "activity_types": "code",
    "crm_assign_cursors": "team_ci",
    "crm_leads": "no::text",
    "crm_teams": "code",
    "customers": "code",
    "record_messages": "res_model || ' ' || res_id::text",
    "record_message_changes": "(SELECT m.res_model || ' ' || m.res_id::text FROM record_messages m"
    " WHERE m.id = record_message_changes.message_id)",
    "saved_views": "screen || ' ' || name",
    "crm_teams_members": "(SELECT code FROM crm_teams WHERE crm_teams.id = crm_teams_members.parent_id)",
    "crm_settings": "'crm'",
    "lot_status": "product || ' / ' || lot",
    "nonconformances": "no::text",
    "policy_versions": "policy || ' ' || version::text || ' ' || locale",
    "production_orders": "no::text",
    "purchase_price_variances": "invoice_no::text || ' / ' || reception_no || '-' || reception_line::text",
    "receptions": "reception_no::text",
    "recipes": "product || ' ' || revision::text",
    "sales_invoices": "COALESCE(NULLIF(invoice_no, ''), no::text)",
    "record_attachments": "res_model || ' ' || res_id::text || ' ' || filename",
    "sales_quotes": "quote_no",
    "sales_quote_revisions": "(SELECT q.quote_no FROM sales_quotes q WHERE q.id = sales_quote_revisions.quote_id"
    " AND q.company_id = sales_quote_revisions.company_id) || '-R' || revision::text",
    "sales_quote_events": "(SELECT q.quote_no FROM sales_quotes q WHERE q.id = sales_quote_events.quote_id"
    " AND q.company_id = sales_quote_events.company_id)",
    "sales_settings": "'sales'",
    "stock_counts": "no::text",
    "stock_movements": "no::text",
    "subscription_events": "event",
}


def _q(name: str) -> str:
    return f'"{name}"'


ACCOUNT_COMPANIES = "(SELECT id FROM companies WHERE account_id = :acc)"
PLATFORM = "EXISTS (SELECT 1 FROM users WHERE account_id = :acc AND platform_role = 'operator')"


@cache
def _owner_sql(table: str, company: bool = False) -> str:
    """The SQL condition keeping the rows of `table` that belong to the account :acc, for columns written as
    "<table>.<column>" (use the table's name, not an alias). From the table's columns: account_id, else company_id
    (the account's companies), else parent_id or message_id (the parent's rows); policy_versions: the platform's account only.
    company: only the caller's company (:comp) where the table has one, not the whole account (a lead: leads.py).
    ValueError for a table that has none of them (a new table in USER_COLUMNS must say how it is owned)."""
    from powererp import models  # noqa: F401  (every table in the metadata)

    t = database.Base.metadata.tables[table]
    if company and "company_id" in t.c:
        return f"{table}.company_id = :comp"
    if "account_id" in t.c:
        if table == "audit_log":
            return f"({table}.account_id = :acc OR (:single AND {table}.account_id IS NULL))"
        return f"{table}.account_id = :acc"
    if "company_id" in t.c:
        return f"{table}.company_id IN {ACCOUNT_COMPANIES}"
    link = next((c for c in ("parent_id", "message_id") if c in t.c), "")
    if link:
        parents = [fk.column.table.name for fk in t.c[link].foreign_keys]
        if len(parents) == 1:
            parent = parents[0]
            return f"{table}.{link} IN (SELECT {parent}.id FROM {parent} WHERE {_owner_sql(parent, company)})"
    if table == "policy_versions":
        return PLATFORM
    raise ValueError(f"{table}: no account_id, company_id or parent_id to limit it to an account")


def _user_sql(table: str) -> str:
    """The account's rows of a table of USER_COLUMNS that hold a user name (_owner_sql, and ROWS)."""
    return f"{_owner_sql(table)} AND {ROWS[table]}" if table in ROWS else _owner_sql(table)


F = TypeVar("F", bound=Callable[..., Any])


def _as_owner(fn: F) -> F:
    """Run the method in database.owner_session() (see the top)."""

    @wraps(fn)
    def run(*args: Any, **kwargs: Any) -> Any:
        with database.owner_session():
            return fn(*args, **kwargs)

    return run  # type: ignore[return-value]


def _iso(v: Any) -> str | None:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.astimezone(UTC).isoformat(timespec="seconds")
    return v.isoformat() if isinstance(v, date) else text(v)


def _like(q: str) -> str:
    return "%" + q.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _re(value: str) -> str:
    """The value as a literal in a PostgreSQL regular expression."""
    return "".join("\\" + ch if not ch.isalnum() else ch for ch in value)


def _scrub(value: Any, find: set[str], new: str) -> tuple[Any, bool]:
    """The JSON value with every string equal (any case) to one of `find` replaced by `new`."""
    if isinstance(value, dict):
        out, hit = {}, False
        for k, v in value.items():
            out[k], h = _scrub(v, find, new)
            hit = hit or h
        return out, hit
    if isinstance(value, list):
        pairs = [_scrub(v, find, new) for v in value]
        return [p[0] for p in pairs], any(p[1] for p in pairs)
    if isinstance(value, str) and value.strip().lower() in find:
        return new, True
    return value, False


def _scrub_keys(value: Any, find: str, new: str) -> tuple[Any, bool]:
    """The JSON value with the user name `find` (any case) replaced by `new` under the keys of USER_KEYS."""
    if isinstance(value, dict):
        out, hit = {}, False
        for k, v in value.items():
            if k in USER_KEYS and isinstance(v, str):
                out[k], h = (new, True) if v.strip().lower() == find else (v, False)
            else:
                out[k], h = _scrub_keys(v, find, new)
            hit = hit or h
        return out, hit
    if isinstance(value, list):
        pairs = [_scrub_keys(v, find, new) for v in value]
        return [p[0] for p in pairs], any(p[1] for p in pairs)
    return value, False


class PrivacyService:
    def __init__(
        self,
        get_setting: Callable[[str, Any], Any],
        set_setting: Callable[[str, str], None],
        today: Callable[[], date] = clock.today,
    ):
        self._get, self._set, self._today = get_setting, set_setting, today
        self._leads = LeadPersons()

    @staticmethod
    def _s():
        return database.current()

    @staticmethod
    def _p(**params: Any) -> dict[str, Any]:
        """The parameters of a statement with the caller's account (:acc, :single) and company (:comp) added."""
        return {
            **params,
            "acc": tenant.account_id(),
            "single": not config.is_saas(),
            "comp": tenant.company_id(),
        }

    # ---------------------------------------------------------------- policy
    @staticmethod
    def policy_key() -> str:
        """The setting that keeps the caller's account's policy: "privacy.policy" in single tenancy (as before), one
        key per account in SaaS ("privacy.policy.<account id>"; a new account starts from the defaults, never from
        another account's officer)."""
        return f"{POLICY_KEY}.{tenant.account_id()}" if config.is_saas() else POLICY_KEY

    def policy(self) -> Row:
        try:
            saved = json.loads(self._get(self.policy_key(), "") or "{}")
        except ValueError:
            saved = {}
        out: Row = {f: text(saved.get(f)) for f in POLICY_FIELDS if f != "iRetentionMonths"}
        months = saved.get("iRetentionMonths", DEFAULT_RETENTION)
        out["iRetentionMonths"] = months if isinstance(months, int) else DEFAULT_RETENTION
        return out

    def save_policy(self, p: Row) -> Row:
        if not isinstance(p, dict):
            raise AppError("invalid_body")
        out: Row = {f: text(p.get(f))[:200] for f in POLICY_FIELDS if f != "iRetentionMonths"}
        email = out["cOfficerEmail"]
        if email and ("@" not in email or " " in email):
            raise AppError("invalid_email", "cOfficerEmail")
        try:
            months = int(text(p.get("iRetentionMonths")) or DEFAULT_RETENTION)
        except ValueError:
            raise AppError("numeric", "iRetentionMonths") from None
        if not 1 <= months <= 600:
            raise AppError("out_of_range", "iRetentionMonths")
        out["iRetentionMonths"] = months
        self._set(self.policy_key(), json.dumps(out, ensure_ascii=False))
        return out

    # ---------------------------------------------------------------- search
    @_as_owner
    def search(self, q: str) -> Row:
        """The persons whose name, user name, e-mail or phone contains q (2 characters at least): {"items", "more"}.
        more: the list was cut (SEARCH_LIMIT leads, and as many of the other kinds): the search must be more precise."""
        q = text(q)
        if len(q) < 2:
            return {"items": [], "more": False}
        like = {"q": _like(q)}
        s = self._s()
        out: list[Row] = []
        for r in s.execute(
            sql(
                "SELECT id, username, name, email, active, last_login FROM users "
                "WHERE account_id = :a AND deleted_at IS NULL AND (lower(username) LIKE :q "
                "OR lower(name) LIKE :q OR lower(email) LIKE :q) ORDER BY lower(name), id"
            ),
            {**like, "a": tenant.account_id()},
        ).mappings():
            out.append(
                self._person(
                    "user",
                    r["id"],
                    r["name"] or r["username"],
                    email=r["email"],
                    where=r["username"],
                    active=r["active"],
                    last=_iso(r["last_login"]),
                    anonymized=r["username"].startswith(ANON_PREFIX),
                )
            )
        known = {
            u.lower()
            for u in s.execute(
                sql("SELECT username FROM users WHERE account_id = :a AND deleted_at IS NULL"),
                {"a": tenant.account_id()},
            ).scalars()
        }
        former: set[str] = set()
        for table, col in USER_COLUMNS:
            former.update(
                v
                for v in s.execute(
                    sql(
                        f"SELECT DISTINCT {_q(col)} FROM {table} WHERE lower({_q(col)}) LIKE :q AND {_user_sql(table)}"
                    ),
                    self._p(**like),
                ).scalars()
                if v and v.lower() not in known and not reserved_username(v) and not v.startswith(ANON_PREFIX)
            )
        out += [self._person("former", name, name, where=name, active=False) for name in sorted(former, key=str.lower)]
        for r in s.execute(
            sql(
                "SELECT k.id, k.name, k.title, k.phone, k.email, c.code, c.name AS cname, c.active FROM customers_contacts k "
                f"JOIN customers c ON c.id = k.parent_id WHERE c.company_id IN {ACCOUNT_COMPANIES} AND "
                "(lower(k.name) LIKE :q OR lower(k.email) LIKE :q OR lower(k.phone) LIKE :q OR lower(k.mobile) LIKE :q) "
                "ORDER BY lower(k.name), k.id"
            ),
            self._p(**like),
        ).mappings():
            out.append(
                self._person(
                    "contact",
                    r["id"],
                    r["name"],
                    email=r["email"],
                    phone=r["phone"],
                    where=f"{r['code']} {r['cname']}".strip(),
                    active=r["active"],
                )
            )
        for r in s.execute(
            sql(
                "SELECT a.id, a.contact, a.phone, a.code AS acode, c.code, c.name AS cname, c.active FROM customers_addresses a "
                f"JOIN customers c ON c.id = a.parent_id WHERE c.company_id IN {ACCOUNT_COMPANIES} AND a.contact <> '' "
                "AND (lower(a.contact) LIKE :q OR lower(a.phone) LIKE :q) ORDER BY lower(a.contact), a.id"
            ),
            self._p(**like),
        ).mappings():
            out.append(
                self._person(
                    "shipto",
                    r["id"],
                    r["contact"],
                    phone=r["phone"],
                    where=f"{r['code']} {r['cname']} / {r['acode']}".strip(),
                    active=r["active"],
                )
            )
        for r in s.execute(
            sql(
                "SELECT id, code, manager, phone, email, active FROM warehouses WHERE manager <> '' AND "
                f"{_owner_sql('warehouses')} AND "
                "(lower(manager) LIKE :q OR lower(email) LIKE :q OR lower(phone) LIKE :q) ORDER BY lower(manager), id"
            ),
            self._p(**like),
        ).mappings():
            out.append(
                self._person(
                    "warehouse",
                    r["id"],
                    r["manager"],
                    email=r["email"],
                    phone=r["phone"],
                    where=r["code"],
                    active=r["active"],
                )
            )
        more = len(out) > SEARCH_LIMIT
        out = out[:SEARCH_LIMIT]
        leads = self._leads.search(q)
        for r in leads[:SEARCH_LIMIT]:
            out.append(
                self._person(
                    "lead",
                    r["no"],
                    r["contact_name"] or r["partner_name"] or r["name"],
                    email=r["email"],
                    phone=r["phone"] or r["mobile"],
                    where=f"#{r['no']} {r['name']}".strip(),
                    active=r["active"],
                    anonymized=self._leads.anonymized(r),
                )
            )
        return {"items": out, "more": more or len(leads) > SEARCH_LIMIT}

    @staticmethod
    def _person(kind: str, ref: Any, name: str, **kw: Any) -> Row:
        return {
            "kind": kind,
            "ref": str(ref),
            "name": name,
            "email": kw.get("email") or "",
            "phone": kw.get("phone") or "",
            "where": kw.get("where") or "",
            "active": bool(kw.get("active")),
            "lastLogin": kw.get("last"),
            "anonymized": bool(kw.get("anonymized")),
        }

    # ---------------------------------------------------------------- one person
    def _user(self, ref: str) -> Row:
        try:
            uid = int(ref)
        except ValueError:
            raise NotFound() from None
        r = (
            self._s()
            .execute(
                sql(
                    "SELECT id, username, name, email, (SELECT code FROM roles WHERE roles.id = users.role_id) AS role, "
                    "lang, active, created_at, last_login, marketing_consent_at IS NOT NULL AS marketing_consent "
                    "FROM users WHERE id = :id AND account_id = :a AND deleted_at IS NULL"
                ),
                {"id": uid, "a": tenant.account_id()},
            )
            .mappings()
            .first()
        )
        if r is None:
            raise NotFound()
        return dict(r)

    def _one(self, kind: str, query: str, ref: str) -> Row:
        try:
            rid = int(ref)
        except ValueError:
            raise NotFound() from None
        r = self._s().execute(sql(query), self._p(id=rid)).mappings().first()
        if r is None:
            raise NotFound()
        return dict(r)

    def _identity(self, kind: str, ref: str) -> tuple[Row, str]:
        """What the ERP keeps on the person itself, and the user name written in the documents ("" for a contact)."""
        if kind == "user":
            u = self._user(ref)
            profile = {
                "username": u["username"],
                "name": u["name"],
                "email": u["email"],
                "role": u["role"],
                "lang": u["lang"],
                "active": u["active"],
                "created": _iso(u["created_at"]),
                "lastLogin": _iso(u["last_login"]),
            }
            return profile, u["username"]
        if kind == "former":
            name = text(ref)
            if not name or reserved_username(name) or self._user_exists(name):
                raise NotFound()  # the ERP's own names, or a user that exists (user:<id>), are not former users
            if not any(self._count(t, c, name) for t, c in USER_COLUMNS):
                raise NotFound()
            # the name and e-mail it had: from what the audit log kept of the user's creation and changes
            found: Row = {"username": name}
            for (details,) in self._s().execute(
                sql(
                    "SELECT details FROM audit_log WHERE screen = 'admin.users' "
                    f"AND lower(details->'sent'->>'username') = :u AND {_owner_sql('audit_log')} ORDER BY at"
                ),
                self._p(u=name.lower()),
            ):
                sent = (details or {}).get("sent") or {}
                found.update({k: text(sent.get(k)) for k in ("name", "email") if text(sent.get(k))})
            return found, name
        if kind == "contact":
            r = self._one(
                kind,
                "SELECT k.name, k.title, k.phone, k.mobile, k.email, k.billing AS invoices, c.code AS customer, "
                "c.name AS customer_name "
                "FROM customers_contacts k JOIN customers c ON c.id = k.parent_id WHERE k.id = :id "
                f"AND c.company_id IN {ACCOUNT_COMPANIES}",
                ref,
            )
            return r, ""
        if kind == "shipto":
            r = self._one(
                kind,
                "SELECT a.contact AS name, a.phone, a.code AS address, a.name AS address_name, a.address1, a.city, "
                "c.code AS customer, c.name AS customer_name FROM customers_addresses a "
                "JOIN customers c ON c.id = a.parent_id WHERE a.id = :id "
                f"AND c.company_id IN {ACCOUNT_COMPANIES}",
                ref,
            )
            return r, ""
        if kind == "warehouse":
            r = self._one(
                kind,
                "SELECT manager AS name, phone, email, code AS warehouse FROM warehouses WHERE id = :id AND "
                + _owner_sql("warehouses"),
                ref,
            )
            return r, ""
        if kind == "lead":
            return self._leads.identity(self._lead(ref)), ""
        raise NotFound()

    def _lead(self, ref: str, lock: bool = False) -> Row:
        try:
            no = int(ref)
        except ValueError:
            raise NotFound() from None
        r = self._leads.get(no, lock) if 0 < no < 2**31 else None
        if r is None:
            raise NotFound()
        return r

    def _user_exists(self, username: str) -> bool:
        found = (
            self._s()
            .execute(
                sql(
                    "SELECT 1 FROM users WHERE lower(username) = :u AND account_id = :a AND deleted_at IS NULL LIMIT 1"
                ),
                {"u": username.lower(), "a": tenant.account_id()},
            )
            .first()
        )
        return found is not None

    def _count(self, table: str, col: str, username: str) -> int:
        return int(
            self._s()
            .execute(
                sql(f"SELECT count(*) FROM {table} WHERE lower({_q(col)}) = :u AND {_user_sql(table)}"),
                self._p(u=username.lower()),
            )
            .scalar()
            or 0
        )

    def _values(self, identity: Row, username: str) -> set[str]:
        """The values that name the person (to find and replace in what the audit log kept)."""
        found = {text(identity.get(k)).lower() for k in ("name", "email", "phone")} | {username.lower()}
        return {v for v in found if len(v) >= 3}

    @_as_owner
    def file(self, kind: str, ref: str) -> Row:
        """The person's file: what is kept on the person, where the user name is written, and the audit events."""
        if kind not in KINDS:
            raise NotFound()
        identity, username = self._identity(kind, ref)
        s = self._s()
        documents = []
        if username:
            for table, col in USER_COLUMNS:
                if table == "audit_log":
                    continue
                n = self._count(table, col, username)
                if n:
                    key = DOC_KEYS.get(table)
                    sample = (
                        list(
                            s.execute(
                                sql(
                                    f"SELECT DISTINCT {key} FROM {table} WHERE lower({_q(col)}) = :u "
                                    f"AND {_user_sql(table)} ORDER BY 1 LIMIT 20"
                                ),
                                self._p(u=username.lower()),
                            ).scalars()
                        )
                        if key
                        else []
                    )
                    documents.append({"table": table, "column": col, "count": n, "records": sample})
        if kind == "lead":
            documents = self._leads.documents(self._lead(ref))
        events = self._events_of(kind, ref, identity, username)
        refusal = self._refusal(kind, identity, ref)
        return {
            "kind": kind,
            "ref": str(ref),
            "identity": {k: (_iso(v) if isinstance(v, date) else v) for k, v in identity.items()},
            "documents": documents,
            "events": len(events),
            "recentEvents": events[:20],
            "canAnonymize": refusal is None,
            "refusal": refusal,
        }

    def _events_of(self, kind: str, ref: str, identity: Row, username: str) -> list[Row]:
        """The audit events of the person's file. A user: theirs, and the ones that name them (_events, 0014). The
        others: every event of the lead itself, and the ones that hold the person (0045 C9: their e-mail or phone when
        no other live record has it, or the object of their own customer or warehouse that names them), with only
        what they say of the person in details (Person.extract; "before" and "after" when the person is there). own:
        an event of the person's own record."""
        if username:
            return self._events(username, self._values(identity, username), MAX_EVENTS)
        person = self._person_of(identity, "")
        table = RECORDS[kind]
        rid = self._lead(ref)["id"] if kind == "lead" else int(ref)
        others = person.without(self._held(person, (table, rid), company=kind == "lead"))
        own, params = self._own_events(kind, ref)
        out = []
        for r in self._holding(person, own, params, company=kind == "lead"):
            if kind == "lead" and r["own"]:
                found = {c: r[c] for c in AUDIT_JSON if r[c]}
            else:
                found = {c: x for c in AUDIT_JSON if (x := others.extract(r[c], r["own"])) is not None}
                if not found:
                    continue
            details = {**found.pop("details", {}), **found}
            out.append({**{k: v for k, v in r.items() if k not in AUDIT_JSON}, "at": _iso(r["at"]), "details": details})
            if len(out) >= MAX_EVENTS:
                break
        return out

    @staticmethod
    def _person_of(identity: Row, username: str, new: str = ANON) -> Person:
        return Person.of(
            [identity.get("name")],
            [identity.get("email")],
            [identity.get("phone"), identity.get("mobile")],
            username=username.lower(),
            new=new,
        )

    def _own_events(self, kind: str, ref: str) -> tuple[str, Row]:
        """The SQL condition of the audit events of the person's own record (the customer of a contact, the warehouse,
        the user, the lead), and its parameters. Read before the record is anonymized."""
        if kind == "lead":
            return self._leads.own_events(self._lead(ref))
        if kind == "user":
            return "(path ~ :own_path)", {"own_path": f"^/api(/v1)?/users/{int(ref)}(/|$)"}
        table = {"contact": "customers_contacts", "shipto": "customers_addresses"}.get(kind)
        if table:
            query = (
                f"SELECT c.code, c.company_id FROM {table} k JOIN customers c ON c.id = k.parent_id WHERE k.id = :id"
            )
        elif kind == "warehouse":
            query = "SELECT code, company_id FROM warehouses WHERE id = :id"
        else:
            return "false", {}  # a former user: the user name in the event tells it
        r = self._s().execute(sql(query), {"id": int(ref)}).mappings().one()
        base = "warehouses" if kind == "warehouse" else "customers"
        return (
            "(company_id = :own_company AND (path ~* :own_path OR (path ~ :own_list AND lower(record) = :own_code)))",
            {
                "own_company": r["company_id"],
                "own_path": f"^/api(/v1)?/{base}/{_re(r['code'])}(/|$)",
                "own_list": f"^/api(/v1)?/{base}/?$",
                "own_code": r["code"].lower(),
            },
        )

    def _holding(self, person: Person, own: str, params: Row, company: bool) -> Iterator[Row]:
        """The audit events (newest first) that may hold the person, narrowed in SQL and streamed: the ones of their
        own record, and those whose text has their e-mail, a phone (phones_sql) or the user name. The caller reads each
        one (Person.scrub), and may change it."""
        find = [_like(json.dumps(v, ensure_ascii=False)[1:-1]) for v in (*person.mails, person.username) if v]
        kept = "LATERAL (SELECT lower(concat(details::text, before::text, after::text)) AS t OFFSET 0) kept"
        rows = self._s().execute(
            sql(
                "SELECT id, at, username, kind, event, screen, method, path, record, status, ip, details, before, "
                f"after, {own} AS own FROM audit_log, {kept} WHERE {_owner_sql('audit_log', company)} "
                f"AND ({own} OR kept.t LIKE ANY(CAST(:find AS text[])) OR {phones_sql('kept.t')}) "
                "ORDER BY at DESC, id DESC"
            ).execution_options(yield_per=500),
            self._p(find=find, **person.sql_phones, **params),
        )
        try:
            for r in rows.mappings():
                yield dict(r)
        finally:
            rows.close()

    def _events(self, username: str, values: set[str], limit: int) -> list[Row]:
        """The audit events of the user, and the ones whose record or one of whose values sent is exactly one of the
        person's values, newest first, `limit` at most. Two bounded reads: the user's own events (always theirs:
        LIMIT in SQL), and the others narrowed by a LIKE, streamed from the database (yield_per) and each checked
        exactly (_names) until `limit` are found."""
        cols = (
            "id, at, username, kind, event, screen, method, path, record, status, ip, details FROM audit_log "
            f"WHERE {_owner_sql('audit_log')} AND"
        )
        order = "ORDER BY at DESC, id DESC"
        s = self._s()
        own: list[Row] = []
        if username:
            own = [
                dict(r)
                for r in s.execute(
                    sql(f"SELECT {cols} lower(username) = :u {order} LIMIT :n"),
                    self._p(u=username.lower(), n=int(limit)),
                ).mappings()
            ]
        named: list[Row] = []
        if values:
            where, params = [], self._p()
            for i, v in enumerate(sorted(values)):
                where.append(f"lower(details::text) LIKE :v{i} OR lower(record) = :r{i}")
                params[f"v{i}"], params[f"r{i}"] = _like(v), v
            mine = ""
            if username:
                mine, params["u"] = "lower(username) <> :u AND ", username.lower()
            rows = s.execute(
                sql(f"SELECT {cols} {mine}({' OR '.join(where)}) {order}").execution_options(yield_per=500),
                params,
            )
            try:
                for r in rows.mappings():
                    if self._names(r, "", values):
                        named.append(dict(r))
                        if len(named) >= limit:
                            break
            finally:
                rows.close()
        both = sorted(own + named, key=lambda e: (e["at"], e["id"]), reverse=True)[: int(limit)]
        return [{**e, "at": _iso(e["at"])} for e in both]

    @staticmethod
    def _names(event: Any, username: str, values: set[str]) -> bool:
        """The event is the person's: done by the user, or its record / a value sent is exactly a value of theirs."""
        if username and text(event["username"]).lower() == username.lower():
            return True
        if text(event["record"]).strip().lower() in values:
            return True
        return bool(_scrub(event["details"] or {}, values, "")[1])

    def _refusal(self, kind: str, identity: Row, ref: str) -> str | None:
        if kind == "lead" and self._leads.anonymized(self._lead(ref)):
            return "already_anonymized"
        if kind == "user":
            if text(identity.get("username")).startswith(ANON_PREFIX):
                return "already_anonymized"
            if identity.get("active"):
                return "user_active"
        return None

    # ---------------------------------------------------------------- export
    @_as_owner
    def export(self, kind: str, ref: str, fmt: str = "json", lang: str = "en") -> tuple[bytes, str, str]:
        """The person's file (Law 25 s. 27: a structured, commonly used format): JSON or a spreadsheet."""
        f = self.file(kind, ref)
        identity, username = self._identity(kind, ref)
        events = self._events_of(kind, ref, identity, username)
        if not username:  # what is given to the person: not who did it, from where, nor which other record it is in
            hidden = {"username": "", "ip": "", "path": "", "record": ""}
            events = [
                {**{k: v for k, v in e.items() if k != "own"}, **({"ip": ""} if e["own"] else hidden)} for e in events
            ]
        data = {
            "exported": clock.utcnow().isoformat(timespec="seconds"),
            "person": f["identity"],
            "kind": kind,
            "documents": f["documents"],
            "auditLog": events,
            "policy": self.policy(),
        }
        if kind == "lead":  # what was written about the prospect and by them, with the texts
            data["history"] = self._leads.history(self._lead(ref))
        name = f"personal-data-{kind}-{ref}"
        if fmt != "xlsx":
            body = json.dumps(data, ensure_ascii=False, indent=2, default=str).encode()
            return body, "application/json", name + ".json"
        return (
            self._xlsx(data, lang == "fr"),
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            (name + ".xlsx"),
        )

    @staticmethod
    def _xlsx(data: Row, fr: bool) -> bytes:
        from openpyxl import Workbook
        from openpyxl.styles import Font

        wb = Workbook()
        ws = wb.active
        ws.title = "Personne" if fr else "Person"
        for k, v in data["person"].items():
            ws.append(sheet_row([k, "" if v is None else str(v)]))
        ws.append([])
        ws.append(["Exporté le (UTC)" if fr else "Exported (UTC)", data["exported"]])
        ws.column_dimensions["A"].width, ws.column_dimensions["B"].width = 22, 50
        docs = wb.create_sheet("Documents")
        docs.append(
            ["Table", "Colonne" if fr else "Column", "Nombre" if fr else "Count", "Fiches" if fr else "Records"]
        )
        for d in data["documents"]:
            docs.append(sheet_row([d["table"], d["column"], d["count"], ", ".join(map(str, d["records"]))]))
        log = wb.create_sheet("Journal d'audit" if fr else "Audit log")
        head = ["at", "username", "kind", "event", "screen", "method", "path", "record", "status", "ip", "details"]
        log.append(head)
        for e in data["auditLog"]:
            log.append(sheet_row(json.dumps(e[h], ensure_ascii=False) if h == "details" else e[h] for h in head))
        sheets = [docs, log]
        if "history" in data:
            hist = wb.create_sheet("Historique" if fr else "History")
            columns = ("at", "kind", "author", "subject", "text", "changes")
            hist.append(columns)
            for h in data["history"]:
                hist.append(sheet_row("\n".join(h[c]) if c == "changes" else h[c] for c in columns))
            sheets.append(hist)
        for sheet in sheets:
            for cell in sheet[1]:
                cell.font = Font(bold=True)
            sheet.freeze_panes = "A2"
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()

    # ---------------------------------------------------------------- anonymize
    @_as_owner
    def anonymize(self, kind: str, ref: str, me: str = "", by_agent: bool = False) -> Row:
        if kind not in KINDS:
            raise NotFound()
        if kind == "lead":
            return self._anonymize_lead(self._lead(ref, lock=True), me)
        done, person, names = self._anonymize(kind, ref, me, by_agent)
        return {**done, "left": self._left(person, names)}

    def _not_by_agent(self, ref: str) -> None:
        """An Agent Key anonymizes no administrator (active or not) and no platform operator, read on the locked row (a
        promotion at the same time ran first): 403 agent_admin_protected (docs/decisions/0051)."""
        s, p = self._s(), {"id": self._user(ref)["id"]}
        s.execute(sql("SELECT 1 FROM users WHERE id = :id FOR UPDATE"), p)
        found = s.execute(
            sql(
                "SELECT 1 FROM users u LEFT JOIN roles r ON r.id = u.role_id "
                "WHERE u.id = :id AND (r.is_admin OR u.platform_role <> '')"
            ),
            p,
        ).first()
        if found is not None:
            raise AppError("agent_admin_protected", status=403)

    def _anonymize(self, kind: str, ref: str, me: str, by_agent: bool = False) -> tuple[Row, Person, list[str]]:
        """Anonymize anyone but a lead: (the answer, the person and the names to look for afterwards (_left): none for
        a user, whose name is replaced everywhere)."""
        if by_agent and kind == "user":
            self._not_by_agent(ref)
        identity, username = self._identity(kind, ref)
        refusal = self._refusal(kind, identity, ref)
        if kind == "user" and me and username.lower() == me.lower():
            refusal = "cannot_anonymize_self"
        if refusal:
            raise AppError(refusal, status=409)
        s = self._s()
        own, own_params = self._own_events(kind, ref)
        rid = 0 if kind == "former" else int(ref)  # _identity found the record with this id
        ref = username if kind == "former" else str(rid)
        new_name = f"{ANON_PREFIX}{rid}" if kind == "user" else ANON_NAME
        if kind == "former":
            new_name = f"{ANON_PREFIX}{secrets.token_hex(4)}"
        changed = 0
        if username:
            for table, col in USER_COLUMNS:
                params = self._p(u=username.lower(), n=new_name)
                extra = ", ip = ''" if table == "audit_log" else ""
                changed += (
                    s.execute(
                        sql(
                            f"UPDATE {table} SET {_q(col)} = :n{extra} WHERE lower({_q(col)}) = :u "
                            f"AND {_user_sql(table)}"
                        ),
                        params,
                    ).rowcount
                    or 0
                )
            changed += self._user_texts(username, new_name)
        if kind == "user":
            s.execute(
                sql(
                    "UPDATE users SET username = :n, name = :name, email = '', active = false, password_hash = :pw, "
                    "failed_logins = 0, locked_until = NULL, session_version = session_version + 1, "
                    "marketing_consent_at = NULL WHERE id = :id AND account_id = :a"
                ),
                {
                    "n": new_name,
                    "name": ANON_NAME,
                    "pw": "!" + secrets.token_hex(16),
                    "id": rid,
                    "a": tenant.account_id(),
                },
            )
        elif kind == "contact":
            s.execute(
                sql(f"DELETE FROM customers_contacts WHERE id = :id AND {_owner_sql('customers_contacts')}"),
                self._p(id=rid),
            )
        elif kind == "shipto":
            s.execute(
                sql(
                    "UPDATE customers_addresses SET contact = '', phone = '' WHERE id = :id "
                    f"AND {_owner_sql('customers_addresses')}"
                ),
                self._p(id=rid),
            )
        elif kind == "warehouse":
            s.execute(
                sql(
                    "UPDATE warehouses SET manager = '', phone = '', email = '' WHERE id = :id "
                    f"AND {_owner_sql('warehouses')}"
                ),
                self._p(id=rid),
            )
        person = self._person_of(identity, username, new_name)
        changed += self._scrub_log(person.without(self._held(person)), own, own_params)
        done = {"ok": True, "kind": kind, "ref": str(ref), "name": new_name, "changed": changed}
        return (done, Person(), []) if username else (done, person, [text(identity.get("name"))])

    def _left(
        self, person: Person, names: list[str], company: bool = False, check: dict[str, list[int]] | None = None
    ) -> list[Row]:
        """What still has the person's e-mail, phone or full name after the anonymization, by place: {"table", "count"
        (rows)}, never left silently (0045 C9): another record's texts, what another record holds, the documents
        issued (0017), a homonym. check: the ids of the rows already known "to check", by table (each row counts once).
        Read by the administrator, who corrects by hand."""
        words = {w for n in names if len(n.split()) > 1 for w in (n, html.escape(n), plain(n))}
        find, mails = ([_like(v) for v in values] for values in (words, person.mails))
        digits = sorted(person.phones)
        # each phone: a LIKE with its digits in order (fast), then its exact form (slow: only on the rows found)
        near = phones_near(digits)
        exact = [rf"(?<![0-9])(1[^0-9a-z]{{0,3}})?{'[^0-9a-z]{0,3}'.join(p)}(?![0-9])" for p in digits]
        check = check or {}
        out = []
        for table in LEFT_TABLES:
            ids = check.get(table, [])
            if not (find or mails or digits or ids):
                continue
            n = (
                self._s()
                .execute(
                    sql(
                        f"SELECT count(*) FROM {table}, LATERAL (SELECT lower({table}::text) AS t OFFSET 0) x WHERE "
                        f"{_owner_sql(table, company)} AND ({table}.id = ANY(CAST(:ids AS bigint[])) "
                        "OR x.t LIKE ANY(CAST(:find AS text[])) "
                        "OR (x.t LIKE '%@%' AND x.t LIKE ANY(CAST(:mails AS text[]))) "
                        "OR EXISTS (SELECT 1 FROM unnest(CAST(:near AS text[]), CAST(:exact AS text[])) p(near, exact) "
                        "WHERE x.t LIKE p.near AND x.t ~ p.exact))"
                    ),
                    self._p(ids=ids, find=find, mails=mails, near=near, exact=exact),
                )
                .scalar_one()
            )
            if n:
                out.append({"table": table, "count": int(n)})
        return out

    def _anonymize_lead(self, lead: Row, me: str) -> Row:
        """The prospect of a lead, read locked, with its own copies and events (leads.py), then what the other events of
        the company kept of them, but for a value another record still holds (the contact of the customer, another
        lead): that record's own file and anonymization cover it."""
        if self._leads.anonymized(lead):
            raise AppError("already_anonymized", status=409)
        held = lambda person, rid: self._held(person, ("crm_leads", rid), company=True)  # noqa: E731
        changed, others, check = self._leads.anonymize(lead, me, held)
        changed += self._scrub_log(others, company=True)
        left = self._left(others, [text(lead["contact_name"])], company=True, check=check)
        done = {"ok": True, "kind": "lead", "ref": str(lead["no"]), "name": ANON_NAME}
        return {**done, "changed": changed, "left": left}

    def _held(self, person: Person, but: tuple[str, int] = ("", 0), company: bool = False) -> Person:
        """What the live records of the account (company: of the caller's company) hold now of these values: a user, a
        customer, a contact, a warehouse, a branch, a lead, the company itself; but: (table, id), the person's own record. Losing it from their
        copies would lose the data of somebody else (0045)."""
        columns: dict[str, tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]] = {  # names, e-mails, phones
            "users": (("name", "username"), ("email", "username"), ()),
            "customers": (("name",), ("email",), ("phone",)),
            "customers_contacts": (("name",), ("email",), ("phone", "mobile")),
            "customers_addresses": (("contact",), (), ("phone",)),
            "warehouses": (("manager",), ("email",), ("phone",)),
            "branches": ((), ("email",), ("phone",)),
            "company_profile": ((), ("email",), ("phone",)),
            "crm_leads": (("contact_name", "partner_name"), ("email",), ("phone", "mobile")),
        }
        forms: tuple[Callable[[str], str], ...] = (name_sql, "lower(trim({}))".format, phone_sql)
        reads = []
        for table, groups in columns.items():
            where = _owner_sql(table, company)
            where += " AND users.deleted_at IS NULL" if table == "users" else ""
            where += f" AND {table}.id <> :but" if table == but[0] else ""
            for what, cols, form in zip("nmp", groups, forms, strict=True):
                for col in cols:
                    value = form(f"{table}.{col}")
                    reads.append(
                        f"SELECT '{what}' AS what, {table}.{col} AS v FROM {table} "
                        f"WHERE {value} = ANY(CAST(:{what} AS text[])) AND {where}"
                    )
        rows = self._s().execute(
            sql(" UNION ".join(reads)),
            self._p(n=list(person.names), m=list(person.mails), p=list(person.phones), but=but[1]),
        )
        found: dict[str, list[str]] = {"n": [], "m": [], "p": []}
        for what, value in rows:
            found[what].append(value)
        return Person.of(found["n"], found["m"], found["p"])

    def _user_texts(self, username: str, new: str) -> int:
        """The user name in the JSON of the CRM (the assignment rules, the saved views, the events of the outbox), in
        the cells of the stored import rows mapped to the salesperson, and in the messages the ERP writes on a record
        ("Assigned to ...")."""
        s, find, n = self._s(), username.lower(), 0
        params = self._p(v=_like(find))
        for table, col in USER_JSON:
            where = f"lower({table}.{col}::text) LIKE :v AND {_owner_sql(table)}"
            for rid, doc in s.execute(sql(f"SELECT id, {col} FROM {table} WHERE {where}"), params).all():
                n += self._save_json(table, col, rid, *_scrub_keys(doc, find, new))
        rows = s.execute(
            sql(
                "SELECT import_rows.id, import_rows.data, j.mapping FROM import_rows JOIN import_jobs j "
                "ON j.id = import_rows.job_id AND j.company_id = import_rows.company_id "
                f"WHERE lower(import_rows.data::text) LIKE :v AND {_owner_sql('import_rows')}"
            ),
            params,
        ).all()
        for rid, cells, mapping in rows:
            mine = {k for k, f in (mapping or {}).items() if f == "cSalesperson"}
            hit = {k: new for k, v in cells.items() if k in mine and text(v).strip().lower() == find}
            n += self._save_json("import_rows", "data", rid, {**cells, **hit}, bool(hit))
        n += (
            s.execute(
                sql(
                    "UPDATE record_messages SET body_html = regexp_replace(body_html, :re, :n, 'gi') "
                    f"WHERE kind = 'system' AND lower(body_html) LIKE :h AND {_owner_sql('record_messages')}"
                ),
                self._p(re=word_sql(html.escape(username)), n=new, h=_like(html.escape(username))),
            ).rowcount
            or 0
        )
        return n

    def _save_json(self, table: str, col: str, rid: int, doc: Any, changed: bool) -> int:
        if changed:
            self._s().execute(
                sql(f"UPDATE {table} SET {col} = CAST(:d AS jsonb) WHERE id = :id AND {_owner_sql(table)}"),
                self._p(d=json.dumps(doc, ensure_ascii=False), id=rid),
            )
        return int(changed)

    def _scrub_log(self, person: Person, own: str = "false", params: Row | None = None, company: bool = False) -> int:
        """Replace the person in what the audit log kept of the changes (of the account, or of the caller's company),
        but for what another live record holds (person.held), which goes only from the object that names the person in
        an event of their own record (Person._of). The path and the record of an event are rewritten for a user only
        (their name and e-mail are in those of the users and sign-in events): elsewhere the same word is a code."""
        s, n = self._s(), 0
        if not person:
            return 0
        mine = _owner_sql("audit_log", company)
        if person.username:
            about = f"{mine} AND (kind = 'security' OR path ~ '^/api(/v1)?/(users|privacy)(/|$)')"
            named = sorted({person.username, *person.free_mails})
            n += (
                s.execute(
                    sql(f"UPDATE audit_log SET record = :n WHERE lower(record) = ANY(CAST(:v AS text[])) AND {about}"),
                    self._p(n=person.new, v=named),
                ).rowcount
                or 0
            )
            n += (
                s.execute(
                    sql(
                        "UPDATE audit_log SET path = regexp_replace(path, :re, :n, 'gi') "
                        f"WHERE lower(path) LIKE :like AND {about}"
                    ),
                    self._p(re="(?<=/)" + _re(person.username) + "(?=/|$)", n=person.new, like=_like(person.username)),
                ).rowcount
                or 0
            )
        for r in self._holding(person, own, params or {}, company):  # streamed: the log may be large
            changed = {}
            for column in AUDIT_JSON:
                doc, hit = person.scrub(r[column], r["own"])
                if hit:
                    changed[column] = json.dumps(doc, ensure_ascii=False)
            if changed:
                to = ", ".join(f"{c} = CAST(:{c} AS jsonb)" for c in changed)
                s.execute(sql(f"UPDATE audit_log SET {to} WHERE id = :id AND {mine}"), self._p(id=r["id"], **changed))
                n += 1
        return n

    # ---------------------------------------------------------------- retention
    @_as_owner
    def due(self) -> Row:
        """The persons kept longer than the retention rule: inactive users without activity for N months, and the
        contacts of inactive customers without an invoice for N months."""
        months = self.policy()["iRetentionMonths"]
        limit = self._today() - timedelta(days=round(months * 30.44))
        cut = datetime.combine(limit, datetime.min.time(), UTC)
        s = self._s()
        out: list[Row] = []
        for r in s.execute(
            sql(
                "SELECT u.id, u.username, u.name, u.email, GREATEST(u.last_login, u.created_at, "
                "(SELECT max(at) FROM audit_log WHERE lower(audit_log.username) = lower(u.username) "
                f"AND {_owner_sql('audit_log')})) AS last "
                "FROM users u WHERE NOT u.active AND u.username NOT LIKE 'anon-%' AND u.account_id = :acc "
                "AND u.deleted_at IS NULL ORDER BY lower(u.name)"
            ),
            self._p(),
        ).mappings():
            if r["last"] is None or r["last"] < cut:
                out.append(
                    self._person(
                        "user",
                        r["id"],
                        r["name"] or r["username"],
                        email=r["email"],
                        where=r["username"],
                        last=_iso(r["last"]),
                    )
                )
        stale = (
            f"SELECT c.id FROM customers c WHERE c.company_id IN {ACCOUNT_COMPANIES} AND NOT c.active AND NOT EXISTS "
            "(SELECT 1 FROM sales_invoices i WHERE i.company_id = c.company_id AND i.customer = c.code AND i.date >= :d)"
        )
        for r in s.execute(
            sql(
                "SELECT k.id, k.name, k.email, k.phone, c.code, c.name AS cname FROM customers_contacts k "
                f"JOIN customers c ON c.id = k.parent_id WHERE c.id IN ({stale}) ORDER BY c.code, k.line_no"
            ),
            self._p(d=limit),
        ).mappings():
            out.append(
                self._person(
                    "contact",
                    r["id"],
                    r["name"],
                    email=r["email"],
                    phone=r["phone"],
                    where=f"{r['code']} {r['cname']}",
                )
            )
        for r in s.execute(
            sql(
                "SELECT a.id, a.contact, a.phone, a.code AS acode, c.code, c.name AS cname FROM customers_addresses a "
                f"JOIN customers c ON c.id = a.parent_id WHERE a.contact <> '' AND c.id IN ({stale}) "
                "ORDER BY c.code, a.line_no"
            ),
            self._p(d=limit),
        ).mappings():
            out.append(
                self._person(
                    "shipto",
                    r["id"],
                    r["contact"],
                    phone=r["phone"],
                    where=f"{r['code']} {r['cname']} / {r['acode']}",
                )
            )
        return {"months": months, "before": limit.isoformat(), "items": out}

    @_as_owner
    def apply_retention(self, me: str = "", by_agent: bool = False) -> Row:
        """Anonymize every person the retention rule lists (never a lead: due). left: what still has one of them, read
        once at the end for all (_left reads whole tables). By an Agent Key: 403 agent_admin_protected, and nobody is
        anonymized, when the list has an administrator or a platform operator (a person applies it then)."""
        items = self.due()["items"]
        persons, names = [], []
        for p in items:
            _done, person, found = self._anonymize(p["kind"], p["ref"], me, by_agent)
            persons.append(person)
            names += found
        everyone = Person(
            mails=frozenset().union(*(p.mails for p in persons)), phones=frozenset().union(*(p.phones for p in persons))
        )
        return {"ok": True, "anonymized": len(items), "left": self._left(everyone, names)}
