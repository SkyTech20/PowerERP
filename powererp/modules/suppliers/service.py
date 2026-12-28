"""The supplier master file: identification, address, payment terms, buyer, TPS / TVQ numbers.

A supplier is found by its code ignoring case (like every code of the ERP). It is not deleted while it is used:
the "supplier" checkers of the ReferenceRegistry (product supplier lines, purchase orders, receptions, supplier
invoices) answer 409 in_use.
"""

from __future__ import annotations

from typing import Any

from powererp.core import versioning
from powererp.core.errors import AppError, NotFound
from powererp.core.http import require
from powererp.core.values import number, text
from powererp.modules.common.forms import Row

TEXT_FIELDS = (
    "cName",
    "cTermCode",
    "cTermDesc",
    "cAddress1",
    "cAddress2",
    "cCity",
    "cProvince",
    "cCountry",
    "cZipCode",
    "cNoTPS",
    "cNoTVQ",
    "cCodeAch",
    "cDescAch",
    "cDeptSauv",
)
INT_FIELDS = ("iTypePO", "iStatutAch")
Rows = list[Row]  # (inside the class, "list" is the list() method)


class SupplierService:
    def __init__(self, repo: Any, references: Any = None) -> None:
        self.repo = repo
        self.references = references  # ReferenceRegistry (kind "supplier"); None: deletes are not checked

    @staticmethod
    def _apply(row: Row, payload: Row) -> None:
        for f in TEXT_FIELDS:
            if f in payload:
                row[f] = text(payload[f])
        for f in INT_FIELDS:
            if f in payload:
                row[f] = int(number(payload[f]))

    def list(self) -> list[Row]:
        return self.repo.all()

    def find(self, code: str) -> Row | None:
        """A supplier by code, ignoring case (None when unknown)."""
        return self.repo.get(text(code)) if text(code) else None

    def name_of(self, code: str) -> str:
        s = self.find(code)
        return s["cName"] if s else ""

    def get(self, code: str) -> Row:
        """A supplier by code, ignoring case (404 when unknown)."""
        row = self.find(code)
        if row is None:
            raise NotFound()
        return row

    def create(self, payload: Row) -> Row:
        require(payload, "cCode", "cName")
        code = text(payload["cCode"])
        if self.repo.get(code):
            raise AppError("duplicate", "cCode", 409)
        row: Row = {"cCode": code, **{f: "" for f in TEXT_FIELDS}, "iTypePO": 1, "iStatutAch": 1}
        self._apply(row, payload)
        versioning.bump(row)
        self.repo.insert(row)
        return row

    def update(self, code: str, payload: Row, if_match: str | None = None) -> Row:
        """Save a supplier: its row read locked, 409 stale_version when the version sent (iVersion or If-Match) is not
        the current one (decision 0047)."""
        row = self.repo.get_for_update(text(code)) if text(code) else None
        if row is None:
            raise NotFound()
        versioning.check(row, versioning.expected(payload, if_match))
        require(payload, "cName")
        self._apply(row, payload)
        versioning.bump(row)
        self.repo.update(row)
        return row

    def delete(self, code: str) -> None:
        """Delete a supplier no product, PO, reception nor supplier invoice uses (409 in_use)."""
        row = self.get(code)
        if self.references is not None:
            self.references.check("supplier", row["cCode"])
        self.repo.delete(row)

    def count(self, active_only: bool = False) -> int:
        return self.repo.count(lambda c: [c["iStatutAch"] == 1]) if active_only else self.repo.count()

    def lookup(self) -> tuple[Rows, int]:
        return [{"code": s["cCode"], "label": s["cName"]} for s in self.repo.all()], 20

    def _distinct(self, code_field: str, label_field: str) -> tuple[Rows, int]:
        seen: dict[str, str] = {}
        for s in self.repo.all():
            if s[code_field] and s[code_field] not in seen:
                seen[s[code_field]] = s[label_field]
        return [{"code": k, "label": v} for k, v in sorted(seen.items())], 200

    def terms_lookup(self) -> tuple[Rows, int]:
        return self._distinct("cTermCode", "cTermDesc")

    def buyers_lookup(self) -> tuple[Rows, int]:
        return self._distinct("cCodeAch", "cDescAch")
