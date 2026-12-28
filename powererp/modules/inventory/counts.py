"""Physical / cycle counts: the sheet built from the stock, the counted quantities, the posting (all or nothing).

Posting locks the count (re-checked Draft on the locked copy), then every counted product (sorted), and only then
reads the stock and computes the differences (decision 0003): a movement posted meanwhile is counted in.
A count states the stock at the end of its date (decision 0048): a line is compared with the book quantity of that day
(every movement dated up to it, that day included) and the difference is posted at that date, so the movements made
since stay. A date in the future is refused, and a date before another posted count of the same stock line.
When that book quantity is no longer the one of the sheet (a movement of the same day or before, entered since), the
program cannot know whether the goods were counted before or after it: 409 count_changed, until the sheet is refreshed
or the user confirms that the counted quantities were taken after those movements.
A line is one stock line: the same product, location, lot and serial number twice on a sheet is refused.
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Iterable
from typing import Any, cast

from powererp import schemas as S
from powererp.core.errors import AppError, NotFound
from powererp.core.values import amount, filter_day, now, number, quantity, text, to_decimal, today
from powererp.modules.common.forms import RecordForm

from .masters import must_exist

Row = dict[str, Any]
EPS = 1e-9


class CountService:
    def __init__(self, repo: Any, stock: Any, warehouses_repo: Any, numbering: Any, username: Callable[[], str]):
        self.repo = repo
        self.stock = stock  # StockService
        self.warehouses_repo = warehouses_repo
        self.numbering = numbering
        self.username = username
        self.form = RecordForm(S.COUNT)
        self.line_form = RecordForm(S.COUNT_LINE)

    @staticmethod
    def view(c: Row) -> Row:
        out = dict(c)
        lines = []
        for ln in c.get("lines", []):
            ln = dict(ln)
            if ln.get("dQtyCounted", "") != "" and c["cStatus"] == "Draft":
                ln["dDiff"] = quantity(number(ln["dQtyCounted"]) - number(ln.get("dQtyExpected")))
            lines.append(ln)
        out["lines"] = lines
        out["lineCount"] = len(lines)
        out["countedLines"] = sum(1 for ln in lines if ln.get("dQtyCounted", "") != "")
        return out

    def list(self) -> list[Row]:
        return self.repo.all()

    def get(self, no: int) -> Row:
        c = self.repo.get(no)
        if c is None:
            raise NotFound()
        return c

    def draft(self, no: int) -> Row:
        """The count, locked until the end of the request, while it is a draft (409 once posted)."""
        c = self.repo.get_for_update(no)
        if c is None:
            raise NotFound()
        if c["cStatus"] != "Draft":
            raise AppError("posted", status=409)
        return c

    def last_posted(self, warehouse: str) -> str:
        """The date of the last posted count of a warehouse ("" = none): the stock of that day was counted."""
        wh = text(warehouse).upper()
        days = [
            text(c.get("dDate"))[:10]
            for c in self.repo.all(lines=False)
            if c.get("cStatus") == "Posted" and text(c.get("cWarehouse")).upper() == wh
        ]
        return max(days, default="")

    def generate(self, c: Row) -> None:
        """Fill the sheet with the balances of the warehouse at the count's date (optionally only some locations /
        products).
        Counted quantities already typed are kept, with their line even when the system has no stock there any more."""
        lp, pp = text(c.get("cLocationPrefix")).upper(), text(c.get("cProductPrefix")).upper()
        keep = {
            self._key(c, ln): {**ln, "dQtyExpected": "0", "dDiff": ""}
            for ln in c.get("lines", [])
            if ln.get("dQtyCounted", "") != ""
        }
        lines = []
        day = self._day(c)
        at = self.stock.balances_at(day, self.stock.changes_after(day, warehouse=c["cWarehouse"]))
        for r in self.stock.stock_rows(bal=at):
            if r["cWarehouse"].upper() != c["cWarehouse"].upper():
                continue
            if lp and not r["cLocation"].upper().startswith(lp):
                continue
            if pp and not r["cProduct"].upper().startswith(pp):
                continue
            typed = keep.pop(self._key(c, r), {})
            lines.append(
                {
                    "cProduct": r["cProduct"],
                    "cDescFR": r["cDescFR"],
                    "cLocation": r["cLocation"],
                    "cLot": r["cLot"],
                    "cSerial": r["cSerial"],
                    "dQtyExpected": r["dQtyOnHand"],
                    "dQtyCounted": typed.get("dQtyCounted", ""),
                    "dDiff": "",
                }
            )
        for k, ln in keep.items():  # counted, outside the selection or without stock at the date
            lines.append({**ln, "dQtyExpected": quantity(at.get(k, {"qty": 0.0})["qty"])})
        c["lines"] = lines

    def _at(self, c: Row, day: str, lines: Iterable[Any]) -> Any:
        """The balances at the end of the count's date, for the products of these lines."""
        products = [text(ln.get("cProduct")) for ln in lines if isinstance(ln, dict)]
        return self.stock.balances_at(day, self.stock.changes_after(day, products, c["cWarehouse"]))

    @staticmethod
    def _day(c: Row) -> str:
        """The date of a count; 422 future_date/dDate when it is after today: nobody has counted yet, and a posted one
        would block the movements of the warehouse until then."""
        day = filter_day(text(c.get("dDate"))[:10], "dDate") or today()
        if day > today():
            raise AppError("future_date", "dDate")
        return day

    @staticmethod
    def _key(c: Row, ln: Row) -> tuple[str, str, str, str, str]:
        """The stock line a line of the count is about (the key of the balances)."""
        codes = (ln["cProduct"], c["cWarehouse"], ln["cLocation"], ln["cLot"], ln["cSerial"])
        product, warehouse, location, lot, serial = (text(x).upper() for x in codes)
        return product, warehouse, location, lot, serial

    def _refuse_later_count(self, c: Row, day: str, counted: Iterable[Row]) -> None:
        """422 before_count when a count posted at a later date counted one of these stock lines: its difference was
        calculated from the stock this one would change."""
        lines = {self._key(c, ln): i for i, ln in enumerate(counted, 1)}
        for head in self.repo.all(lines=False):
            if head["cStatus"] != "Posted" or text(head.get("dDate"))[:10] <= day:
                continue
            if text(head["cWarehouse"]).upper() != text(c["cWarehouse"]).upper():
                continue
            other = self.repo.get(head["iNo"]) or head
            for ln in other.get("lines", []):
                if ln.get("dQtyCounted", "") != "" and (i := lines.get(self._key(other, ln))) is not None:
                    detail = f"line {i}: {ln['cProduct']} {ln['cLocation']}".strip()
                    raise AppError("before_count", "dDate", detail=f"{text(other['dDate'])[:10]} ({detail})")

    def _fill(self, c: Row, p: Row, is_new: bool) -> None:
        if c["cStatus"] != "Draft":
            raise AppError("posted", status=409)
        day_before = text(c.get("dDate"))[:10]
        self.form.apply(c, p, skip=() if is_new else ("cWarehouse",))
        wh = must_exist(self.warehouses_repo.get, c, "cWarehouse", required=True)
        assert wh is not None
        c["cWarehouse"] = wh["cCode"]
        c["dDate"] = day = self._day(c)
        moved = not is_new and day != day_before  # the expected quantities are those of the date
        if "lines" not in p:
            if moved:
                at = self._at(c, day, c.get("lines", []))
                for ln in c.get("lines", []):
                    ln["dQtyExpected"] = quantity(at.get(self._key(c, ln), {"qty": 0.0})["qty"])
            return
        at = self._at(c, day, p.get("lines") or [])
        lines = []
        seen: dict[tuple[str, str, str, str], int] = {}
        for i, ln in enumerate(p.get("lines") or [], 1):
            if not isinstance(ln, dict):
                continue
            row = self.line_form.apply(self.line_form.blank(), ln)
            if not row["cProduct"]:
                continue
            if row["dQtyCounted"] != "" and number(row["dQtyCounted"]) < 0:
                raise AppError("negative", "lines", detail=f"line {i}: {row['cProduct']}")
            prod = self.stock.products_repo.get(row["cProduct"])
            if prod is None:
                raise AppError("unknown_ref", "lines", detail=f"line {i}: {row['cProduct']}")
            row["cProduct"] = prod["cCode"]
            row["cDescFR"] = prod.get("cDescFR", "")
            row["cLocation"] = row["cLocation"].upper()
            k4 = (prod["cCode"].upper(), row["cLocation"], row["cLot"].upper(), row["cSerial"].upper())
            if k4 in seen:  # two lines of one stock line: posting would count it twice
                where = " ".join(x for x in (prod["cCode"], row["cLocation"], row["cLot"], row["cSerial"]) if x)
                raise AppError("duplicate", "lines", detail=f"line {i} = line {seen[k4]}: {where}")
            seen[k4] = i
            if moved or not row["dQtyExpected"]:
                row["dQtyExpected"] = quantity(at.get(self._key(c, row), {"qty": 0.0})["qty"])
            row["dDiff"] = ""
            lines.append(row)
        c["lines"] = lines

    def create(self, p: Row) -> Row:
        c = {**self.form.blank(), "cStatus": "Draft", "lines": []}
        self._fill(c, p, True)
        if not c["lines"]:
            self.generate(c)
        c["iNo"] = self.numbering.next("STOCK_COUNT")
        c["cUser"] = self.username()
        self.repo.insert(c)
        return c

    def update(self, no: int, p: Row) -> Row:
        work = copy.deepcopy(self.draft(no))
        self._fill(work, p, False)
        self.repo.update(work)
        return work

    def delete(self, no: int) -> None:
        self.repo.delete(self.draft(no))

    def regenerate(self, no: int) -> Row:
        c = self.draft(no)
        self.generate(c)
        self.repo.update(c)
        return c

    def _refuse_changed(self, c: Row, counted: Iterable[Row], at: Any) -> None:
        """409 count_changed when the book quantity of a counted line is no longer the one of the sheet; detail: the
        lines, with the quantity expected on the sheet and the one of now."""
        changed = []
        for i, ln in enumerate(counted, 1):
            expected = quantity(at.get(self._key(c, ln), {"qty": 0.0})["qty"])
            if number(ln.get("dQtyExpected")) != number(expected):
                place = {f: ln[f] for f in ("cProduct", "cLocation", "cLot", "cSerial")}
                changed.append({"iLine": i, **place, "dQtyExpected": ln["dQtyExpected"], "dQtyNow": expected})
        if changed:
            raise AppError("count_changed", "lines", 409, detail=cast(Any, changed))

    def post(self, no: int, confirmed: bool = False) -> Row:
        """One CNT movement per counted line whose quantity differs from the stock at the end of the count's date,
        posted at that date. Lines without a counted quantity are ignored. All or nothing: every movement is checked
        before the first one is posted. 422 insufficient_stock when a difference would leave a negative stock on a day
        since the count, in a warehouse that does not allow it: more went out than what was counted.
        409 count_changed when the stock of the date is no longer the one of the sheet, unless `confirmed`: the
        quantities were counted after the movements entered since the sheet was made.
        A count that leaves less than what is reserved is posted (the shelf is what it is) and reported in `warnings`
        (code reserved_above_stock): the reservations of that stock line are over-committed."""
        c = self.draft(no)  # locked: a second post waits here, then sees Posted
        counted = [ln for ln in c.get("lines", []) if ln.get("dQtyCounted", "") != ""]
        if not counted:
            raise AppError("nothing_counted", "lines")
        day = self._day(c)
        self.stock.lock_products(ln["cProduct"] for ln in counted)  # then the products, before reading the stock
        self._refuse_later_count(c, day, counted)
        changes = self.stock.changes_after(day, [ln["cProduct"] for ln in counted], c["cWarehouse"])
        bal, at = self.stock.balances(), self.stock.balances_at(day, changes)
        if not confirmed:
            self._refuse_changed(c, counted, at)
        lowest = {}
        if not (self.stock.warehouse(c["cWarehouse"]) or {}).get("lAllowNegative"):
            lowest = self.stock.lowest_after(at, changes)
        staged: list[tuple[Row, Row]] = []
        warnings: list[Row] = []
        for i, ln in enumerate(counted, 1):
            k = self._key(c, ln)
            b = bal.get(k, {"qty": 0.0, "reserved": 0.0})
            expected = at.get(k, {"qty": 0.0})["qty"]
            diff = round(number(ln["dQtyCounted"]) - expected, 6)
            ln["dQtyExpected"] = quantity(expected)
            ln["dDiff"] = quantity(diff)
            if b["qty"] + diff < b["reserved"] - EPS:
                warnings.append(
                    {
                        "iLine": i,
                        "cProduct": ln["cProduct"],
                        "code": "reserved_above_stock",
                        "detail": quantity(b["reserved"]),
                    }
                )
            if abs(diff) < EPS:
                continue
            where = f"line {i}: {ln['cProduct']} {ln['cLocation']}".strip()
            if diff < 0 and k in lowest and lowest[k] >= -EPS and lowest[k] + diff < -EPS:
                raise AppError("insufficient_stock", "lines", detail=where)
            m = self.stock.movement_from(
                {
                    "cType": "CNT",
                    "cProduct": ln["cProduct"],
                    "dQty": diff,
                    "cWarehouse": c["cWarehouse"],
                    "cLocation": ln["cLocation"],
                    "cLot": ln["cLot"],
                    "cSerial": ln["cSerial"],
                    "cDocType": "CNT",
                    "cDocNo": str(no),
                    "cReason": c.get("cDescription", ""),
                    "dDate": day,
                }
            )
            try:
                prod = self.stock.check(m, [s for s, _p in staged])
            except AppError as e:
                raise AppError(e.code, "lines", e.status, detail=where) from None
            staged.append((m, prod))
        posted, value = [], to_decimal(0)
        for m, prod in staged:
            done = self.stock.post(m, prod)
            posted.append(done["iNo"])
            value += to_decimal(done["dValue"])
        c.update(
            {
                "cStatus": "Posted",
                "dPosted": now(),
                "movements": posted,
                "dValueDiff": amount(value),
            }
        )
        self.repo.update(c)
        return {**c, "warnings": warnings}
