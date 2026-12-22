"""The record scope of the caller (docs/decisions/0039 section 5, 0041 section 12.2): which sales / CRM records a user
sees, applied on top of the company / branch filter of decision 0038 (a sub-user with `all` still sees only its
companies and branches).

A role has `record_scope` (roles.record_scope):
- own: the records whose salesperson is the user, or nobody (unassigned);
- team: those, plus the records of one of the user's teams (the teams come from the CRM, `teams_of`);
- all: every record (the roles that existed before migration 0056, so nobody lost access).
An administrator, an Agent Key (within its account, 0038), the API key and the start-up are always `all`.

The one helper of every query that applies it (customers now; CRM leads, activities, quotes and orders later):
    scope = current_record_scope()
    rows = repo.all(where=lambda c: scope.where(c["cSalesperson"], c["cTeam"]))   # SQL, in the repository
    if not scope.allows(row["cSalesperson"], row["cTeam"]): raise NotFound()      # one record: 404, never 403
A record outside the scope answers 404 `not_found`, so its existence does not leak.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import ColumnElement, and_, false, func, or_, true

from powererp.core.values import text

OWN, TEAM, ALL = "own", "team", "all"
SCOPES = (OWN, TEAM, ALL)

# the teams of a user name (the CRM teams module gives it; none until then)
TeamsOf = Callable[[str], Iterable[str]]


@dataclass(frozen=True)
class RecordScope:
    kind: str = ALL
    user: str = ""  # the user name (own / team)
    teams: frozenset[str] = field(default_factory=frozenset)  # lower-case team codes (team)

    @property
    def is_all(self) -> bool:
        return self.kind == ALL

    def allows(self, salesperson: Any, team: Any = "") -> bool:
        """Whether a record with this salesperson / team is inside the scope (the check of one record)."""
        if self.is_all:
            return True
        person = text(salesperson).strip().lower()
        if person in ("", self.user.lower()):
            return True
        return self.kind == TEAM and text(team).strip().lower() in self.teams

    def where(self, salesperson: Any, team: Any = None) -> list[ColumnElement[bool]]:
        """The SQL conditions of a list (AND-ed with the tenant's): none for `all`."""
        if self.is_all:
            return []
        person = func.lower(func.coalesce(salesperson, ""))
        conds: list[ColumnElement[bool]] = [person == "", person == self.user.lower() if self.user else false()]
        if self.kind == TEAM and team is not None and self.teams:
            conds.append(func.lower(func.coalesce(team, "")).in_(sorted(self.teams)))
        return [or_(*conds)]

    def where_all(self, salesperson: Any, team: Any = None) -> ColumnElement[bool]:
        """where() as one condition (true for `all`)."""
        conds = self.where(salesperson, team)
        return and_(*conds) if conds else true()


EVERYTHING = RecordScope(ALL)


def scope_of(kind: str, user: str, admin: bool = False, teams_of: TeamsOf | None = None) -> RecordScope:
    """The scope of a user of a role (kind = roles.record_scope); an administrator is always `all`."""
    if admin or kind not in (OWN, TEAM):
        return EVERYTHING
    teams = frozenset(text(t).strip().lower() for t in (teams_of(user) if teams_of and kind == TEAM else ()))
    return RecordScope(kind, text(user), teams - {""})


def current_record_scope(teams_of: TeamsOf | None = None) -> RecordScope:
    """The scope of the caller of this request: the logged-in user's role; `all` for an administrator, an Agent Key,
    the API key, and outside a request (start-up, seed, background jobs that act for the company)."""
    from powererp.modules.auth import current_agent, current_user  # the login module keeps the session

    if current_agent() is not None:
        return EVERYTHING
    try:
        user = current_user()
    except RuntimeError:  # outside a request
        return EVERYTHING
    if user is None:  # the API key (the guard refused anyone else)
        return EVERYTHING
    return scope_of(text(user.get("record_scope")) or ALL, text(user["username"]), bool(user["is_admin"]), teams_of)
