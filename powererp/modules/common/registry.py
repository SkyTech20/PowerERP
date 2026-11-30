"""Registries that let modules work together without importing each other (dependency inversion).

ReferenceRegistry: before a record is deleted, the modules that point to it say whether it is still used.
    references.register("tax_group", lambda code: products.uses_tax_group(code))
    references.check("tax_group", "QC")     # 409 in_use when a checker says yes
LookupRegistry: the short code / label lists of the screens' select fields (/api/lookups/<kind>).
DashboardRegistry: the figures each module adds to the dashboard (/api/summary).
"""

from __future__ import annotations

import inspect
from collections import defaultdict
from collections.abc import Callable, Mapping
from typing import Any

from powererp.core.errors import AppError
from powererp.core.values import text

# A lookup: fn() or fn(args) -> (rows [{"code", "label"}], default limit); args: the query string of the request
# (lang, the parent of the list...), given by the route, so the lookups never read the request themselves.
Lookup = Callable[..., tuple[list[dict], int]]


class ReferenceRegistry:
    def __init__(self) -> None:
        self._checkers: dict[str, list[Callable[[str], bool]]] = defaultdict(list)

    def register(self, kind: str, is_used: Callable[[str], bool]) -> None:
        self._checkers[kind].append(is_used)

    def is_used(self, kind: str, code: str) -> bool:
        return any(check(code) for check in self._checkers[kind])

    def check(self, kind: str, code: str) -> None:
        if self.is_used(kind, code):
            raise AppError("in_use", status=409)


def _takes_args(fn: Callable[..., Any]) -> bool:
    try:
        params = inspect.signature(fn).parameters.values()
    except (TypeError, ValueError):
        return False
    return any(p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD, p.VAR_POSITIONAL) for p in params)


class LookupRegistry(dict):
    """kind -> function returning (rows [{"code", "label"}], default limit)."""

    def register(self, kind: str, fn: Lookup) -> None:
        self[kind] = fn

    def call(self, kind: str, args: Mapping[str, str] | None = None) -> tuple[list[dict], int]:
        """The rows of a lookup; a lookup taking an argument gets the query string (args)."""
        fn = self[kind]
        return fn(args or {}) if _takes_args(fn) else fn()


def label_lookup(service, fr_fields: tuple[str, ...], en_fields: tuple[str, ...] | None = None, keep=None, limit=200):
    """A lookup of a master file: code + label in the language asked (args lang=fr|en, French by default).
    The fields of a language are tried in order: the first one filled is the label (cDescEN, else cDescFR)."""
    en_fields = en_fields or fr_fields

    def fn(args: Mapping[str, str] | None = None) -> tuple[list[dict], int]:
        fields = fr_fields if ((args or {}).get("lang") or "fr") != "en" else en_fields
        rows = []
        for r in service.repo.all(lines=False):
            if keep and not keep(r):
                continue
            rows.append({"code": r["cCode"], "label": next((text(r.get(f)) for f in fields if text(r.get(f))), "")})
        return rows, limit

    return fn
