"""Saved views of the list screens (docs/decisions/0041 §2.3, wave W2 task B): a named set of filters, a sort and the
columns shown, kept per user, or shared with the whole company or with one sales team.

GET    /api/v1/saved-views?screen=        the views the caller sees on that screen: its own, the company's, those of
                                         its teams (a user who may edit the shared views sees every shared one)
POST   /api/v1/saved-views                {screen, name, filters, sort, columns, isDefault, shared, team} -> 201
PUT    /api/v1/saved-views/<id>           the same fields (a shared view: only with the action below)
DELETE /api/v1/saved-views/<id>

A screen takes saved views once its module registers it (register_screen: the filters it accepts, with their allowed
values, its sort keys and its columns): an unknown filter, sort or column is 422 invalid_filter (field = its name).
Access: the view permission of the screen ("<screen>:view", else 403 forbidden) and its plan feature through the
capability service (powererp/core/capabilities.check, "view": a saved view is a preference, it stays usable while
the module is read only); a shared view needs "<screen>:edit_shared_views" (403 forbidden/shared). The routes are
open to any signed-in person in permissions.py (the checks are here, per screen); a key (API key, Agent Key) has no
person: 403 forbidden. Another user's private view answers 404. ERP_TENANCY=single: the plan check lets everything
through, as everywhere.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from flask import Blueprint, Flask, jsonify, request
from sqlalchemy import delete, func, insert, or_, select, update
from sqlalchemy.exc import IntegrityError

from powererp import database
from powererp.container import Container
from powererp.core import capabilities, clock, permissions, tenant
from powererp.core.errors import AppError, NotFound
from powererp.core.http import json_payload
from powererp.core.security import current_can
from powererp.core.values import text
from powererp.models.views import saved_views

Row = dict[str, Any]
MAX_NAME = 80
MAX_VALUE = 200
TeamsOf = Callable[[str], Iterable[str]]


@dataclass(frozen=True)
class ViewScreen:
    """What a screen accepts in a saved view. filters: name -> the allowed values (a tuple), or None for any short
    text / number / boolean."""

    screen: str
    filters: Mapping[str, tuple[Any, ...] | None] = field(default_factory=dict)
    sorts: tuple[str, ...] = ()
    columns: tuple[str, ...] = ()


class SavedViewService:
    def __init__(self, teams_of: TeamsOf | None = None, team_exists: Callable[[str], bool] | None = None) -> None:
        self.screens: dict[str, ViewScreen] = {}
        self.teams_of = teams_of or (lambda _u: ())
        self.team_exists = team_exists or (lambda _t: False)

    def register_screen(self, spec: ViewScreen) -> None:
        self.screens[spec.screen] = spec

    # ------------------------------------------------------------ the caller
    @staticmethod
    def _me() -> Row:
        from powererp.modules.auth import current_agent, current_user

        if current_agent() is not None:
            raise AppError("forbidden", status=403)
        try:
            user = current_user()
        except RuntimeError:
            user = None
        if user is None:
            raise AppError("forbidden", status=403)
        return user

    def _spec(self, screen: str, action: str = "view") -> ViewScreen:
        spec = self.screens.get(screen)
        if spec is None:
            raise AppError("invalid_choice", "screen")
        if not current_can(f"{screen}:view"):
            raise AppError("forbidden", "screen", status=403)
        feature = permissions.feature_of_screen(screen)
        if feature:
            capabilities.check(tenant.company_id(), feature, action)
        return spec

    @staticmethod
    def _may_share(screen: str) -> bool:
        return current_can(f"{screen}:edit_shared_views")

    def _my_teams(self, user: Row) -> list[str]:
        return sorted({text(t).strip().lower() for t in self.teams_of(text(user["username"]))} - {""})

    # ------------------------------------------------------------ views
    @staticmethod
    def view(r: Mapping[str, Any], me: int) -> Row:
        mine = r["user_id"] == me
        return {
            "id": r["id"],
            "screen": r["screen"],
            "name": r["name"],
            "filters": r["filters"] or {},
            "sort": r["sort"],
            "columns": r["columns"] or [],
            "isDefault": bool(r["is_default"]),
            "shared": r["user_id"] is None,
            "team": r["team"],
            "mine": mine,
            "createdBy": r["created_by"],
        }

    def _visible(self, user: Row, screen: str) -> list[Any]:
        t = saved_views
        conds = [*tenant.scope(t), t.c.screen == screen]
        if self._may_share(screen):
            conds.append(or_(t.c.user_id == user["id"], t.c.user_id.is_(None)))
        else:
            teams = self._my_teams(user)
            shared = t.c.user_id.is_(None) & (
                (t.c.team == "") | (func.lower(t.c.team).in_(teams) if teams else (t.c.team == ""))
            )
            conds.append(or_(t.c.user_id == user["id"], shared))
        return conds

    def search(self, screen: str) -> list[Row]:
        user = self._me()
        self._spec(text(screen))
        t = saved_views
        q = select(t).where(*self._visible(user, text(screen)))
        # mine first, then the team ones, then the company ones; by name
        q = q.order_by(t.c.user_id.is_(None), t.c.team == "", t.c.name_ci, t.c.id)
        return [self.view(dict(r), int(user["id"])) for r in database.current().execute(q).mappings()]

    def _get(self, user: Row, view_id: int, lock: bool = False) -> Row:
        t = saved_views
        q = select(t).where(*tenant.scope(t), t.c.id == view_id)
        if lock:
            q = q.with_for_update()
        r = database.current().execute(q).mappings().first()
        if r is None:
            raise NotFound()
        row = dict(r)
        if row["user_id"] is not None and row["user_id"] != user["id"]:
            raise NotFound()  # another user's private view: its existence does not leak
        visible = database.current().execute(
            select(t.c.id).where(*self._visible(user, row["screen"]), t.c.id == view_id)
        )
        if visible.first() is None:
            raise NotFound()
        return row

    # ------------------------------------------------------------ checks
    def _clean(self, spec: ViewScreen, body: Mapping[str, Any], user: Row, before: Row | None) -> Row:
        name = text(body.get("name") if "name" in body or before is None else before["name"]).strip()
        if not name:
            raise AppError("required", "name")
        if len(name) > MAX_NAME:
            raise AppError("invalid_value", "name", detail=f"max {MAX_NAME}")
        filters = body.get("filters", before["filters"] if before else {}) or {}
        if not isinstance(filters, dict):
            raise AppError("invalid_filter", "filters")
        clean: Row = {}
        for k, v in filters.items():
            if k not in spec.filters:
                raise AppError("invalid_filter", str(k)[:60])
            if v is None or v == "":
                continue
            if not isinstance(v, str | int | float | bool) or (isinstance(v, str) and len(v) > MAX_VALUE):
                raise AppError("invalid_filter", k)
            allowed = spec.filters[k]
            if allowed is not None and v not in allowed and str(v) not in {str(a) for a in allowed}:
                raise AppError("invalid_filter", k)
            clean[k] = v
        sort = text(body.get("sort", before["sort"] if before else ""))
        if sort and sort not in spec.sorts:
            raise AppError("invalid_filter", "sort")
        columns = body.get("columns", before["columns"] if before else []) or []
        if not isinstance(columns, list) or any(not isinstance(c, str) or c not in spec.columns for c in columns):
            raise AppError("invalid_filter", "columns")
        shared = bool(body.get("shared")) if "shared" in body else (before is not None and before["user_id"] is None)
        team = text(body.get("team", before["team"] if before else "")).strip()
        if shared:
            if not self._may_share(spec.screen):
                raise AppError("forbidden", "shared", status=403)
            if team and not self.team_exists(team):
                raise AppError("unknown_ref", "team")
        else:
            team = ""
        return {
            "name": name,
            "filters": clean,
            "sort": sort,
            "columns": list(dict.fromkeys(columns)),
            "user_id": None if shared else user["id"],
            "team": team,
            "is_default": bool(body.get("isDefault", before["is_default"] if before else False)),
        }

    def _unset_defaults(self, values: Row, screen: str, keep: int | None) -> None:
        """One default per owner and screen (a user; the company; a team)."""
        if not values["is_default"]:
            return
        t = saved_views
        owner = t.c.user_id.is_(None) if values["user_id"] is None else t.c.user_id == values["user_id"]
        conds = [*tenant.scope(t), t.c.screen == screen, owner, t.c.is_default.is_(True)]
        if values["user_id"] is None:
            conds.append(t.c.team == values["team"])
        if keep is not None:
            conds.append(t.c.id != keep)
        database.current().execute(update(t).where(*conds).values(is_default=False))

    def _write(self, fn: Callable[[], Any]) -> Any:
        s = database.current()
        try:
            with s.begin_nested():
                return fn()
        except IntegrityError:
            raise AppError("duplicate", "name", status=409) from None

    # ------------------------------------------------------------ writes
    def create(self, body: Mapping[str, Any]) -> Row:
        user = self._me()
        spec = self._spec(text(body.get("screen")))
        values = self._clean(spec, body, user, None)
        t = saved_views
        self._unset_defaults(values, spec.screen, None)
        now = clock.utcnow()

        def add() -> Any:
            return (
                database.current()
                .execute(
                    insert(t)
                    .values(
                        company_id=tenant.company_id(),
                        screen=spec.screen,
                        created_by=text(user["username"]),
                        created_at=now,
                        updated_at=now,
                        **values,
                    )
                    .returning(t)
                )
                .mappings()
                .one()
            )

        return self.view(self._write(add), int(user["id"]))

    def update(self, view_id: int, body: Mapping[str, Any]) -> Row:
        user = self._me()
        before = self._get(user, view_id, lock=True)
        spec = self._spec(before["screen"])
        if before["user_id"] is None and not self._may_share(spec.screen):
            raise AppError("forbidden", "shared", status=403)
        values = self._clean(spec, body, user, before)
        self._unset_defaults(values, spec.screen, view_id)
        t = saved_views

        def save() -> Any:
            return (
                database.current()
                .execute(
                    update(t)
                    .where(*tenant.scope(t), t.c.id == view_id)
                    .values(updated_at=clock.utcnow(), **values)
                    .returning(t)
                )
                .mappings()
                .one()
            )

        return self.view(self._write(save), int(user["id"]))

    def delete(self, view_id: int) -> None:
        user = self._me()
        before = self._get(user, view_id, lock=True)
        self._spec(before["screen"])
        if before["user_id"] is None and not self._may_share(before["screen"]):
            raise AppError("forbidden", "shared", status=403)
        t = saved_views
        database.current().execute(delete(t).where(*tenant.scope(t), t.c.id == view_id))


PENDING = "saved_view_screens"


def declare(c: Container, spec: ViewScreen) -> None:
    """A module's list screen takes saved views. The service is made by the CRM module (register below, with its
    teams); a module registered before it (sales: the quotes) is kept in the container and added when it is made."""
    if "saved_views" in c:
        c.get("saved_views").register_screen(spec)
    elif PENDING in c:
        c.get(PENDING).append(spec)
    else:
        c.register(PENDING, [spec])


def register(
    app: Flask, c: Container, teams_of: TeamsOf | None = None, team_exists: Callable[[str], bool] | None = None
) -> SavedViewService:
    """The service (container "saved_views") and its routes; once per app (the CRM module calls it)."""
    if "saved_views" in c:
        return c.get("saved_views")  # type: ignore[no-any-return]
    service = c.register("saved_views", SavedViewService(teams_of, team_exists))
    for spec in c.get(PENDING) if PENDING in c else ():  # the screens of the modules registered before (declare)
        service.register_screen(spec)
    bp = Blueprint("views", __name__)

    @bp.route("/api/v1/saved-views", methods=["GET"])
    def saved_views_list():
        return jsonify({"items": service.search(text(request.args.get("screen")))})

    @bp.route("/api/v1/saved-views", methods=["POST"])
    def saved_views_create():
        return jsonify(service.create(json_payload())), 201

    @bp.route("/api/v1/saved-views/<int:view_id>", methods=["PUT", "DELETE"])
    def saved_view_item(view_id):
        if request.method == "DELETE":
            service.delete(view_id)
            return jsonify({"ok": True})
        return jsonify(service.update(view_id, json_payload()))

    app.register_blueprint(bp)
    return service
