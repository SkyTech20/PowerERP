"""Roles (Administration > Roles): what each role may open and do, and the history of every change.

A role has a code, a description (FR/EN), an active flag and its permissions ("<screen>:<action>", see
powererp/core/permissions.py). The administrator role (is_admin) has every permission and cannot be changed or
deleted. A role given to a user cannot be deleted; an inactive role gives its users no access.
Every change is written to role_history: created (copied from), updated (fields: old -> new), permissions
(added / removed), demo (put back by the demo data) and deleted.

The record scope of a role (cRecordScope: own / team / all, powererp/core/record_scope.py): own by default for a new
role, all for the roles that existed before migration 0056; an administrator role is always all.
The presets (docs/decisions/0041 section 12.2: sales rep, manager, finance, marketing, owner) are starting points:
GET /api/v1/roles/presets lists them, POST /api/roles with cPreset creates a role from one (its permissions, scope
and descriptions, unless the request gives its own); the role is then edited like any other.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from sqlalchemy import delete, func, select

from powererp import database
from powererp.core import clock, tenant
from powererp.core import permissions as P
from powererp.core.errors import AppError
from powererp.core.values import text
from powererp.models import Role, RoleHistory, RolePermission, User
from powererp.models.core import ADMIN_ROLE, RECORD_SCOPES, USER_ROLE

Row = dict[str, Any]
CODE = re.compile(r"^[A-Z0-9][A-Z0-9_-]{0,29}$")

# Example roles of the demo data (put back by Administration > System settings > reset).
DEMO_ROLES: tuple[Row, ...] = (
    {
        "cCode": "SALES",
        "cDescFR": "Comptoir des ventes",
        "cDescEN": "Sales desk",
        "permissions": [
            "sales.customers:view",
            "sales.customers:create",
            "sales.customers:edit",
            "sales.priceLists:view",
            "sales.invoices:view",
            "sales.invoices:create",
            "sales.invoices:edit",
            "sales.invoices:delete",
            "sales.invoices:post",
            "sales.invoices:print",
            "inv.items:view",
            "inv.stock:view",
            "crm.contacts:view",
            "admin.taxes:view",
        ],
    },
    {
        "cCode": "PRODUCTION",
        "cDescFR": "Planification de la production",
        "cDescEN": "Production planning",
        "permissions": [
            f"{s.key}:{a}"
            for s in P.SCREENS
            if s.module == "prod"
            for a in s.actions
            if a != "approve" and not (s.key == "prod.recipes" and a == "delete")
        ]
        + ["inv.items:view", "inv.stock:view", "inv.setup:view"]
        + [f"{s.key}:{a}" for s in P.SCREENS if s.module == "qa" for a in s.actions if a != "delete"]
        + ["rep.scor:view"],
    },
    {
        "cCode": "WAREHOUSE",
        "cDescFR": "Entrepôt et inventaires",
        "cDescEN": "Warehouse and counts",
        "permissions": [
            "inv.items:view",
            "inv.stock:view",
            "inv.movements:view",
            "inv.movements:create",
            "inv.movements:edit",
            "inv.replenishment:view",
            "inv.count:view",
            "inv.count:create",
            "inv.count:edit",
            "inv.count:post",
            "qa.lots:view",
            "qa.nc:view",
            "qa.nc:create",
            "inv.warehouses:view",
            "inv.params:view",
            "inv.params:edit",
            "pur.receptions:view",
            "pur.receptions:create",
            "pur.receptions:edit",
            "pur.receptions:post",
            "rep.scor:view",
        ],
    },
)


def _sales_screens(*actions_of: tuple[str, tuple[str, ...]]) -> list[str]:
    """Permissions "<screen>:<action>" of the screens named, keeping only the actions a screen has ("*" = all)."""
    out: list[str] = []
    for key, actions in actions_of:
        screen = P.SCREEN_BY_KEY.get(key)
        if screen is None:  # a screen of a later wave: its preset line is ignored until it exists
            continue
        out += [f"{key}:{a}" for a in screen.actions if "*" in actions or a in actions]
    return P.clean(out)


ALL_ACTIONS = ("*",)
VIEW = ("view",)
# The CRM of a sales rep (0041 §12.2 "full on own; no merge"): its leads (no delete: a manager's or the owner's) and its
# follow-ups; the record scope keeps it to its own.
REP_CRM = (
    ("crm.pipeline", ("view", "create", "edit", "convert", "close")),
    ("crm.activities", ALL_ACTIONS),
)
# The quotes (0041 §4 and §12.2, wave 7; screen sales.quotes): a rep creates, edits (submit and revise are "edit"),
# sends and records the acceptance of its quotes, prints them and converts them (the action exists ahead of its route,
# which comes with the orders, W4). No delete (not in the §12.2 matrix) and no approve / reprice: the discount approval
# is the manager's (a rep never approves).
REP_QUOTES = ("view", "create", "edit", "send", "accept", "print", "convert")
# The role presets of docs/decisions/0041 section 12.2 (the screens of today; orders, payments, portal and marketing
# add theirs when they exist: a line naming a screen that does not exist yet is ignored). key -> (FR, EN, record
# scope, permissions)
PRESETS: dict[str, tuple[str, str, str, Any]] = {
    "rep": (
        "Représentant des ventes",
        "Sales representative",
        "own",
        lambda: _sales_screens(
            ("sales.customers", ("view", "create", "edit")),
            ("sales.priceLists", VIEW),
            ("sales.invoices", VIEW),
            ("inv.items", VIEW),
            *REP_CRM,
            ("crm.contacts", VIEW),
            ("sales.quotes", REP_QUOTES),
        ),
    ),
    "manager": (
        "Directeur des ventes",
        "Sales manager",
        "team",
        lambda: _sales_screens(
            ("sales.customers", ALL_ACTIONS),
            ("sales.priceLists", ("view", "create", "edit")),
            ("sales.invoices", VIEW),
            ("inv.items", VIEW),
            ("inv.stock", VIEW),
            # the CRM data of the team (wave 6): import, duplicates and merge, the pipeline's shared views (with the
            # pipeline it saves them on) and the owner report
            ("crm.import", ALL_ACTIONS),
            ("crm.duplicates", ALL_ACTIONS),
            ("crm.pipeline", ("view", "create", "edit", "convert", "close", "edit_shared_views")),
            ("crm.activities", ALL_ACTIONS),
            ("crm.contacts", VIEW),
            ("crm.report", VIEW),
            # the quotes of the team: + approve (the discount threshold) and reprice (wave 7)
            ("sales.quotes", ALL_ACTIONS),
        ),
    ),
    "finance": (
        "Finances",
        "Finance",
        "all",
        lambda: _sales_screens(
            ("sales.customers", VIEW),
            ("sales.priceLists", VIEW),
            ("sales.invoices", ALL_ACTIONS),
            ("inv.items", VIEW),
            ("crm.pipeline", VIEW),
            ("crm.contacts", VIEW),
            ("sales.quotes", ("view", "print")),
        ),
    ),
    "marketing": (
        "Marketing",
        "Marketing",
        "all",
        lambda: _sales_screens(("sales.customers", VIEW), ("crm.pipeline", VIEW), ("crm.contacts", VIEW)),
    ),
    "owner": ("Propriétaire", "Owner", "all", lambda: P.all_permissions()),
}


def presets() -> list[Row]:
    """The role presets: [{cPreset, cDescFR, cDescEN, cRecordScope, permissions}]."""
    return [
        {"cPreset": key, "cDescFR": fr, "cDescEN": en, "cRecordScope": scope, "permissions": perms()}
        for key, (fr, en, scope, perms) in PRESETS.items()
    ]


def _record_scope(value: Any) -> str:
    scope = text(value).strip().lower()
    if scope not in RECORD_SCOPES:
        raise AppError("invalid_choice", "cRecordScope")
    return scope


def _view(r: Role, perms: list[str], users: int) -> Row:
    return {
        "cCode": r.code,
        "cDescFR": r.desc_fr,
        "cDescEN": r.desc_en,
        "lAdmin": bool(r.is_admin),
        "lActive": bool(r.active),
        "cRecordScope": "all" if r.is_admin else r.record_scope,
        "iUsers": users,
        "iScreens": len(P.SCREENS) if r.is_admin else len({p.split(":")[0] for p in perms if p.endswith(":view")}),
        "permissions": P.all_permissions() if r.is_admin else P.clean(perms),
    }


class RoleService:
    def __init__(self, username: Callable[[], str]):
        self.username = username

    # ---------------------------------------------------------------- reading
    @staticmethod
    def _perms(s) -> dict[int, list[str]]:
        out: dict[int, list[str]] = {}
        for role_id, perm in s.execute(select(RolePermission.role_id, RolePermission.permission)):
            out.setdefault(role_id, []).append(perm)
        return out

    @staticmethod
    def _users(s) -> dict[int, int]:
        q = select(User.role_id, func.count()).where(User.deleted_at.is_(None)).group_by(User.role_id)
        return dict(s.execute(q).all())  # type: ignore[arg-type]

    def rows(self) -> list[Row]:
        s = database.current()
        perms, users = self._perms(s), self._users(s)
        roles = s.scalars(select(Role).where(Role.account_id == tenant.account_id()).order_by(Role.code))
        return [_view(r, perms.get(r.id, []), users.get(r.id, 0)) for r in roles]

    @staticmethod
    def _by_code(s, code: str) -> Role | None:
        """The role of the account with this code, whatever its case."""
        return s.scalar(
            select(Role).where(Role.account_id == tenant.account_id(), func.upper(Role.code) == text(code).upper())
        )

    def _find(self, s, code: str) -> Role:
        role = self._by_code(s, code)
        if role is None:
            raise AppError("not_found", status=404)
        return role

    def get(self, code: str) -> Row:
        s = database.current()
        role = self._find(s, code)
        perms = list(s.scalars(select(RolePermission.permission).where(RolePermission.role_id == role.id)))
        users = [
            {"id": u.id, "username": u.username, "name": u.name, "active": u.active}
            for u in s.scalars(select(User).where(User.role_id == role.id).order_by(User.username))
        ]
        row = _view(role, perms, len(users))
        row["users"] = users
        return row

    def history(self, code: str) -> list[Row]:
        s = database.current()
        rows = s.scalars(
            select(RoleHistory)
            .where(
                RoleHistory.account_id == tenant.account_id(), func.upper(RoleHistory.role_code) == text(code).upper()
            )
            .order_by(RoleHistory.at.desc(), RoleHistory.id.desc())
        )
        return [
            {
                "dAt": h.at.isoformat() if h.at else None,
                "cUser": h.username,
                "cChange": h.change,
                "details": h.details or {},
            }
            for h in rows
        ]

    def catalog(self) -> list[Row]:
        """The screens a role can be given, in menu order, with their actions."""
        return [{"cScreen": s.key, "cModule": s.module, "actions": list(s.actions)} for s in P.SCREENS]

    # ---------------------------------------------------------------- changes
    def _log(self, s, code: str, change: str, details: Row) -> None:
        s.add(
            RoleHistory(
                account_id=tenant.account_id(),
                at=clock.utcnow(),
                role_code=code,
                username=self.username(),
                change=change,
                details=details,
            )
        )

    @staticmethod
    def _fields(p: Row, existing: Role | None = None) -> Row:
        row = {
            "desc_fr": text(p.get("cDescFR")) if "cDescFR" in p or existing is None else existing.desc_fr,
            "desc_en": text(p.get("cDescEN")) if "cDescEN" in p or existing is None else existing.desc_en,
            "active": (
                p.get("lActive", True) in (True, 1, "1", "true", "on")
                if "lActive" in p or existing is None
                else existing.active
            ),
            # a new role sees its own records unless told otherwise (docs/decisions/0039 section 5)
            "record_scope": (
                _record_scope(p.get("cRecordScope"))
                if text(p.get("cRecordScope"))
                else (existing.record_scope if existing is not None else "own")
            ),
        }
        if not row["desc_fr"]:
            raise AppError("required", "cDescFR")
        return row

    @staticmethod
    def _wanted(p: Row) -> list[str]:
        perms = p.get("permissions") or []
        if not isinstance(perms, list):
            raise AppError("invalid_body", "permissions")
        unknown = sorted({str(x) for x in perms} - set(P.all_permissions()))
        if unknown:
            raise AppError("invalid_body", "permissions", detail=", ".join(unknown))
        wanted = P.clean(str(x) for x in perms)
        # an action without the view of its screen would show nothing: the view comes with it
        views = {p.split(":")[0] + ":view" for p in wanted}
        return P.clean([*wanted, *views])

    @staticmethod
    def _from_preset(p: Row) -> Row:
        """The request with the preset's descriptions, scope and permissions where it gives none of its own."""
        key = text(p.get("cPreset")).strip().lower()
        if key not in PRESETS:
            raise AppError("invalid_choice", "cPreset")
        fr, en, scope, perms = PRESETS[key]
        out = {"cDescFR": fr, "cDescEN": en, "cRecordScope": scope, "permissions": perms(), **p}
        for f, v in (("cDescFR", fr), ("cDescEN", en), ("cRecordScope", scope)):
            out[f] = out[f] if text(out.get(f)) else v
        if not out.get("permissions"):
            out["permissions"] = perms()
        return out

    def create(self, p: Row) -> Row:
        code = text(p.get("cCode")).upper()
        if not code:
            raise AppError("required", "cCode")
        if not CODE.match(code):
            raise AppError("bad_code", "cCode")
        if text(p.get("cPreset")):
            if text(p.get("cCopyFrom")):
                raise AppError("invalid_value", "cPreset", detail="cPreset or cCopyFrom")
            p = self._from_preset(p)
        fields = self._fields(p)
        copy_from = text(p.get("cCopyFrom"))
        s = database.current()
        if self._by_code(s, code) is not None:
            raise AppError("duplicate", "cCode", status=409)
        src = self._find(s, copy_from) if copy_from else None
        if src is not None and "permissions" not in p:  # copied as is (the screen sends what was adjusted)
            perms = (
                P.all_permissions()
                if src.is_admin
                else P.clean(s.scalars(select(RolePermission.permission).where(RolePermission.role_id == src.id)))
            )
        else:
            perms = self._wanted(p)
        role = Role(account_id=tenant.account_id(), code=code, is_admin=False, **fields)
        s.add(role)
        s.flush()
        s.add_all(RolePermission(role_id=role.id, permission=x) for x in perms)
        details: Row = {"permissions": len(perms)}
        if src is not None:
            details["copiedFrom"] = src.code
        self._log(s, code, "created", details)
        return self.get(code)

    def update(self, code: str, p: Row) -> Row:
        s = database.current()
        role = self._find(s, code)
        if role.is_admin:
            raise AppError("admin_role", status=409)
        fields = self._fields(p, role)
        names = {"desc_fr": "cDescFR", "desc_en": "cDescEN", "active": "lActive", "record_scope": "cRecordScope"}
        changed = {names[k]: [getattr(role, k), v] for k, v in fields.items() if getattr(role, k) != v}
        for k, v in fields.items():
            setattr(role, k, v)
        if changed:
            self._log(s, role.code, "updated", changed)
        if "permissions" in p:
            before = set(s.scalars(select(RolePermission.permission).where(RolePermission.role_id == role.id)))
            after = set(self._wanted(p))
            added, removed = P.clean(after - before), P.clean(before - after)
            if added or removed:
                s.execute(delete(RolePermission).where(RolePermission.role_id == role.id))
                s.add_all(RolePermission(role_id=role.id, permission=x) for x in P.clean(after))
                self._log(s, role.code, "permissions", {"added": added, "removed": removed})
        code = role.code
        return self.get(code)

    def delete(self, code: str) -> None:
        s = database.current()
        role = self._find(s, code)
        if role.is_admin:
            raise AppError("admin_role", status=409)
        if s.scalar(select(func.count()).select_from(User).where(User.role_id == role.id)):
            raise AppError("in_use", status=409)
        self._log(s, role.code, "deleted", {"cDescFR": role.desc_fr})
        s.delete(role)

    # ---------------------------------------------------------------- demo data
    def load_demo(self, _data: Row | None = None) -> None:
        """Puts the example roles back as in the demo (other roles are left alone)."""
        s = database.current()
        for d in DEMO_ROLES:
            role = self._by_code(s, d["cCode"])
            if role is None:
                role = Role(account_id=tenant.account_id(), code=d["cCode"], is_admin=False)
                s.add(role)
            role.desc_fr, role.desc_en, role.active = d["cDescFR"], d["cDescEN"], True
            s.flush()
            before = set(s.scalars(select(RolePermission.permission).where(RolePermission.role_id == role.id)))
            after = set(P.clean(d["permissions"]))
            if before == after:
                continue
            s.execute(delete(RolePermission).where(RolePermission.role_id == role.id))
            s.add_all(RolePermission(role_id=role.id, permission=x) for x in P.clean(after))
            self._log(s, role.code, "demo", {"added": P.clean(after - before), "removed": P.clean(before - after)})


def create_account_roles(s: Any, account_id: int, by: str = "system", user_permissions: tuple[str, ...] = ()) -> dict:
    """The built-in roles of a new account (the sign-up, docs/decisions/0038 section 1): ADMIN (every permission,
    cannot be changed) and USER (user_permissions, none by default: the administrator gives them). Both written to
    role_history. Returns {code: id}. In the caller's transaction."""
    out: dict[str, int] = {}
    for code, fr, en, admin in (
        (ADMIN_ROLE, "Administrateur", "Administrator", True),
        (USER_ROLE, "Utilisateur", "User", False),
    ):
        role = Role(
            account_id=account_id,
            code=code,
            desc_fr=fr,
            desc_en=en,
            is_admin=admin,
            record_scope="all" if admin else "own",
        )
        s.add(role)
        s.flush()
        out[code] = int(role.id)
        perms = [] if admin else P.clean(user_permissions)
        s.add_all(RolePermission(role_id=role.id, permission=x) for x in perms)
        s.add(
            RoleHistory(
                account_id=account_id,
                at=clock.utcnow(),
                role_code=code,
                username=by,
                change="created",
                details={"note": "new account", **({"permissions": perms} if perms else {})},
            )
        )
    s.flush()
    return out
