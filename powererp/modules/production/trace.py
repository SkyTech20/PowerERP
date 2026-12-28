"""Traceability of a lot (step 3 of the SCOR / ISO plan): where it comes from, where it went, and what a recall must reach.

From the stock movements (every movement keeps its document: REC reception, PROD production order, SO sales invoice,
MAN / CNT / INV adjustments) and the lots the production orders used and made (M3b), co-products and by-products
included (docs/decisions/0010: a lot made by an order may be of the order's product or of a co-product):
- origin (one step back, then on): the receptions of the lot (supplier, supplier lot, PO) and, for a lot made here,
  the lots of the materials each production order used, followed back the same way down to the suppliers;
- uses (one step forward, then on): the production orders that used the lot and the lots they made (the main
  product and its co-products / by-products), followed forward the same way;
- recall: for the lot and every lot made from it (directly or not): the customers it was sold to (invoice, date,
  quantity, less what came back on a credit note), the stock still on hand (warehouse, location) and the orders
  still open that use or make one of them;
- timeline: every stock movement of the lot.
A lot reached twice in a tree is shown in full once; the next times it is a reference (lRef, no children), and a lot
reached again inside its own branch is a loop (lLoop): the trees stay as big as the genealogy, never exponential.
Everything is read by lot, as the trace goes (breadth first): the data of a TraceData (repository.py, indexed
queries), or, without one, the lists of the services (memory, tests).
export() writes the same as a spreadsheet (.xlsx: Summary, Origin, Uses, Customers, Stock, Movements).
Nothing is changed: this only reads.
"""

from __future__ import annotations

import io
from collections import defaultdict
from collections.abc import Callable, Iterable
from typing import Any

from powererp.core import spreadsheet
from powererp.core.errors import AppError, NotFound
from powererp.core.values import number, quantity, text

from .costs import live_outputs

Row = dict[str, Any]
Rows = list[Row]
Key = tuple[str, str]  # (product, lot), upper case
EPS = 1e-9
MAX_DEPTH = 25
OPEN = ("released", "in_progress", "completed")


def key(product: Any, lot: Any) -> Key:
    return text(product).upper(), text(lot).upper()


def output_key(order: Row, out: Row) -> Key:
    """The (product, lot) of a lot an order made: its product (a co-product), else the order's."""
    return key(text(out.get("cProduct")) or order["cProduct"], out.get("cLot"))


class MemoryTraceData:
    """The questions of TraceData answered from the lists of the services (memory repositories, unit tests)."""

    def __init__(self, get: Callable[[str], Any]):
        self._get = get

    def _moves(self) -> Rows:
        return list(self._get("stock").ledger.all())

    def movements(self, keys: Iterable[Key]) -> Rows:
        want = set(keys)
        return [m for m in self._moves() if text(m.get("cLot")) and key(m["cProduct"], m["cLot"]) in want]

    def lot_products(self) -> list[str]:
        seen: dict[str, str] = {}
        for m in self._moves():
            if text(m.get("cLot")):
                seen.setdefault(m["cProduct"].upper(), m["cProduct"])
        return [seen[k] for k in sorted(seen)]

    def product_lots(self, product: str) -> Rows:
        p = text(product).upper()
        seen: dict[str, Row] = {}
        for m in self._moves():
            if m["cProduct"].upper() == p and text(m.get("cLot")):
                row = seen.setdefault(m["cLot"].upper(), {"cLot": m["cLot"], "dExpiry": ""})
                exp = text(m.get("dExpiry"))[:10]
                if exp and (not row["dExpiry"] or exp < row["dExpiry"]):
                    row["dExpiry"] = exp
        return [seen[k] for k in sorted(seen)]

    def _orders(self) -> Rows:
        return list(self._get("orders").repo.all())

    def orders_making(self, keys: Iterable[Key]) -> Rows:
        want = set(keys)
        return [o for o in self._orders() if any(output_key(o, out) in want for out in o.get("outputs", []))]

    def orders_using(self, keys: Iterable[Key]) -> Rows:
        want = set(keys)
        return [
            o for o in self._orders() if any(key(i["cComponent"], i.get("cLot")) in want for i in o.get("issues", []))
        ]

    def sold(self, movement_nos: Iterable[int]) -> dict[int, Row]:
        nos = {int(n) for n in movement_nos if n}
        out: dict[int, Row] = {}
        try:
            invoices = self._get("invoices").repo.all()
        except KeyError:  # no sales module
            return out
        for inv in invoices:
            if inv.get("cStatus") != "posted":
                continue
            for a in inv.get("allocations", []):
                if a.get("iMovement") and int(a["iMovement"]) in nos:
                    out[int(a["iMovement"])] = inv
        return out


class _Context:
    """What one trace reads, loaded lot by lot as the trace reaches it, and kept for the rest of the trace."""

    def __init__(self, data: Any, find: Callable[[str], Row | None], balances: dict[Any, Row]):
        self.data = data
        self.expiry: dict[Key, str] = {}  # the date of the lots in stock (the earliest: a lot has one)
        for (p, _w, _loc, lot, _s), b in balances.items():
            day = text(b.get("dExpiry"))[:10]
            if day and b["qty"] > EPS:
                self.expiry[p, lot] = min(day, self.expiry.get((p, lot), day))
        self.find = find
        self._moves: dict[Key, Rows] = {}
        self._made_by: dict[Key, list[tuple[Row, Row]]] = {}
        self._used_by: dict[Key, list[tuple[Row, float]]] = {}
        self._products: dict[str, Row] = {}
        self.lot_name: dict[Key, str] = {}
        self.receptions: dict[str, Row] = {}
        self.sold: dict[int, Row] = {}

    def product(self, code: str) -> Row:
        if code not in self._products:
            self._products[code] = self.find(code) or {}
        return self._products[code]

    def load(self, keys: Iterable[Key]) -> None:
        """Read the movements and the orders of the lots not read yet (one query each for all of them)."""
        new = sorted({k for k in keys if k not in self._moves})
        if not new:
            return
        for k in new:
            self._moves[k] = []
            self._made_by[k] = []
            self._used_by[k] = []
        for m in sorted(self.data.movements(new), key=lambda m: int(m.get("iNo") or 0)):
            k = key(m["cProduct"], m["cLot"])
            if k in self._moves:
                self._moves[k].append(m)
                self.lot_name.setdefault(k, m["cLot"])
        wanted = set(new)
        for o in self.data.orders_making(new):
            for out in live_outputs(o):  # a report reversed made nothing (0049)
                ok = output_key(o, out)
                if text(out.get("cLot")) and ok in wanted:
                    self._made_by[ok].append((o, out))
        for o in self.data.orders_using(new):
            net: dict[Key, float] = defaultdict(float)
            for i in o.get("issues", []):
                if text(i.get("cLot")):
                    net[key(i["cComponent"], i["cLot"])] += number(i["dQty"])
            for k, q in net.items():
                if k in wanted and q > EPS:
                    self._used_by[k].append((o, q))
        self.sold.update(self.data.sold(m.get("iNo") for k in new for m in self._moves[k] if m["cDocType"] == "SO"))

    def moves(self, k: Key) -> Rows:
        self.load([k])
        return self._moves[k]

    def made_by(self, k: Key) -> list[tuple[Row, Row]]:
        self.load([k])
        return self._made_by[k]

    def used_by(self, k: Key) -> list[tuple[Row, float]]:
        self.load([k])
        return self._used_by[k]


class TraceService:
    def __init__(self, deps: dict[str, Callable[[], Any]]):
        """deps: stock, orders (ProductionOrderService), receptions (ReceptionService), invoices (sales), products (find),
        lot_status (quality: the status of the lots); data (optional: a TraceData, the indexed queries; without it
        the lists of the services are read); logo (optional: the company logo as PNG bytes, or None)."""
        self.deps = deps

    def _get(self, name: str) -> Any:
        return self.deps[name]()

    def _data(self) -> Any:
        return self._get("data") if "data" in self.deps else MemoryTraceData(self._get)

    # ---------------------------------------------------------- lookups
    def products(self, fields: tuple[str, ...] = ("cDescFR",)) -> Rows:
        """The products that have lots in the stock (code, label = description; both descriptions for a change of language)."""
        find = self._get("products")
        rows = []
        for code in self._data().lot_products():
            p = find(code) or {"cCode": code}
            label = next((p[f] for f in fields if p.get(f)), "")
            rows.append(
                {
                    "code": p["cCode"],
                    "label": label,
                    "cDescFR": text(p.get("cDescFR")),
                    "cDescEN": text(p.get("cDescEN")),
                }
            )
        return rows

    def lots(self, product: str) -> Rows:
        """The lots of a product known to the stock (code = lot; label = expiry, on hand)."""
        p = text(product).upper()
        on_hand: dict[str, float] = defaultdict(float)
        for (bp, _w, _l, lot, _s), b in self._get("stock").balances().items():
            if bp == p:
                on_hand[lot] += b["qty"]
        rows = []
        for r in self._data().product_lots(product):
            parts = [r["dExpiry"], quantity(on_hand.get(r["cLot"].upper(), 0.0))]
            rows.append({"code": r["cLot"], "label": " · ".join(x for x in parts if x)})
        return rows

    # ---------------------------------------------------------- trace
    def trace(self, product: str, lot: str) -> Row:
        """Where a lot came from and where it went. The product and the lot are required (422 required), an
        unknown lot is 404 unknown_lot."""
        if not text(product):
            raise AppError("required", "cProduct")
        if not text(lot):
            raise AppError("required", "cLot")
        ctx = _Context(self._data(), self._get("products"), self._get("stock").balances())
        k = key(product, lot)
        if not ctx.moves(k):
            raise AppError("unknown_lot", "cLot", 404)
        origin = self._origin(ctx, k, 0, set(), set())
        uses = self._uses(ctx, k, 0, set(), set())
        reached = self._reached(ctx, k)
        prod = ctx.product(k[0])
        recall = self._recall(ctx, reached)
        statuses = self._statuses()
        for n in recall["lots"] + recall["stock"]:
            n["cStatus"] = statuses.get(key(n["cProduct"], n["cLot"]), "released")
        return {
            "cProduct": prod.get("cCode", k[0]),
            "cLot": ctx.lot_name.get(k, lot),
            "cStatus": statuses.get(k, "released"),
            "cDescFR": text(prod.get("cDescFR")),
            "cDescEN": text(prod.get("cDescEN")),
            "cUOM": text(prod.get("cStockUOM")),
            "origin": origin,
            "uses": uses,
            "recall": recall,
            "movements": [self._movement(ctx, m) for m in ctx.moves(k)],
        }

    def _statuses(self) -> dict[Key, str]:
        """The status of the lots (quality: released when the lot has none)."""
        try:
            return self._get("lot_status").statuses()
        except KeyError:  # no quality module
            return {}

    def _node(self, ctx: _Context, k: Key) -> Row:
        prod = ctx.product(k[0])
        dated = (text(m.get("dExpiry"))[:10] for m in reversed(ctx.moves(k)) if text(m.get("dExpiry")))
        expiry = ctx.expiry.get(k) or next(dated, "")  # nothing left in stock: the last date it had
        return {
            "cProduct": prod.get("cCode", k[0]),
            "cLot": ctx.lot_name.get(k, k[1]),
            "cDescFR": text(prod.get("cDescFR")),
            "cDescEN": text(prod.get("cDescEN")),
            "cUOM": text(prod.get("cStockUOM")),
            "dExpiry": expiry,
        }

    def _origin(self, ctx: _Context, k: Key, depth: int, path: set[Key], shown: set[Key]) -> Row:
        """path: the lots of this branch (a loop); shown: the lots already shown in full in the tree (a reference)."""
        node = {**self._node(ctx, k), "sources": [], "inputs": []}
        if k in path or depth > MAX_DEPTH:
            node["lLoop"] = True
            return node
        if k in shown:
            node["lRef"] = True  # shown in full above: not again
            return node
        shown.add(k)
        path = path | {k}
        for m in ctx.moves(k):
            q = number(m["dQty"])
            if m["cDocType"] == "REC" and m["cType"] == "IN":
                node["sources"].append(self._reception(ctx, k, m))
            elif m["cDocType"] not in ("PROD", "SO") and (
                m["cType"] == "IN" or (m["cType"] in ("ADJ", "CNT") and q > 0)
            ):
                node["sources"].append(
                    {
                        "cKind": "other",
                        "cDocType": m["cDocType"],
                        "cDocNo": text(m.get("cDocNo")),
                        "dDate": text(m["dDate"])[:10],
                        "dQty": m["dQty"],
                    }
                )
        made = ctx.made_by(k)
        used: list[tuple[Row, dict[Key, float]]] = []
        for o, out in made:
            node["sources"].append(
                {
                    "cKind": "production",
                    "iOrder": o["iNo"],
                    "dDate": text(out.get("dDate")),
                    "dQty": out["dQty"],
                    "cStatus": o["cStatus"],
                    "cOutputKind": text(out.get("cKind")) or "main",
                }
            )
            if any(u["iNo"] == o["iNo"] for u, _i in used):
                continue  # several reports of the lot by one order: its materials are listed once
            inputs: dict[Key, float] = defaultdict(float)
            for i in o.get("issues", []):
                if text(i.get("cLot")):
                    inputs[key(i["cComponent"], i["cLot"])] += number(i["dQty"])
            used.append((o, inputs))
        ctx.load(ck for _o, inputs in used for ck in inputs)  # the next level in one go
        for o, inputs in used:
            for ck, q in inputs.items():
                if q > EPS:
                    child = self._origin(ctx, ck, depth + 1, path, shown)
                    node["inputs"].append({**child, "iOrder": o["iNo"], "dQtyUsed": quantity(q)})
        return node

    def _reception(self, ctx: _Context, k: Key, m: Row) -> Row:
        no = text(m.get("cDocNo"))
        if no not in ctx.receptions:
            try:
                ctx.receptions[no] = self._get("receptions").get(no)
            except (NotFound, AppError, LookupError):  # a reception deleted since: the movement keeps what is needed
                ctx.receptions[no] = {}
        rec = ctx.receptions[no] or {}
        line: Row = next(
            (ln for ln in rec.get("lines", []) if key(ln.get("CodeArticle"), ln.get("cLot")) == k),
            {},
        )
        return {
            "cKind": "reception",
            "cDocNo": no,
            "dDate": text(m["dDate"])[:10],
            "dQty": m["dQty"],
            "cSupplier": text(rec.get("CodeFournisseur")) or text(m.get("cReason")),
            "cSupplierName": text(rec.get("Fournisseur")),
            "cSupplierLot": text(line.get("cSupplierLot")),
            "cPO": text(rec.get("NoBonCommande")),
        }

    @staticmethod
    def _made(o: Row) -> list[tuple[Key, float, str]]:
        """The lots an order made: (product, lot), quantity, kind (main, coproduct, byproduct)."""
        made: dict[Key, float] = defaultdict(float)
        kinds: dict[Key, str] = {}
        for out in live_outputs(o):
            if text(out.get("cLot")):
                ok = output_key(o, out)
                made[ok] += number(out["dQty"])
                kinds.setdefault(ok, text(out.get("cKind")) or "main")
        return [(k, q, kinds[k]) for k, q in made.items()]

    def _uses(self, ctx: _Context, k: Key, depth: int, path: set[Key], shown: set[Key]) -> Row:
        node = {**self._node(ctx, k), "orders": []}
        if k in path or depth > MAX_DEPTH:
            node["lLoop"] = True
            return node
        if k in shown:
            node["lRef"] = True
            return node
        shown.add(k)
        path = path | {k}
        orders = ctx.used_by(k)
        ctx.load(ok for o, _q in orders for ok, _m, _kind in self._made(o))
        for o, q in orders:
            node["orders"].append(
                {
                    "iOrder": o["iNo"],
                    "cStatus": o["cStatus"],
                    "cProduct": o["cProduct"],
                    "dQtyUsed": quantity(q),
                    "outputs": [
                        {**self._uses(ctx, ok, depth + 1, path, shown), "dQtyMade": quantity(oq), "cOutputKind": kind}
                        for ok, oq, kind in self._made(o)
                    ],
                }
            )
        return node

    def _reached(self, ctx: _Context, start: Key) -> list[Key]:
        """The lot and every lot made from it, directly or not (co-products included; breadth first, one level
        of queries at a time)."""
        out, level = [start], [start]
        seen = {start}
        while level:
            ctx.load(level)
            nxt: list[Key] = []
            for k in level:
                for o, _q in ctx.used_by(k):
                    for mk, _m, _kind in self._made(o):
                        if mk not in seen:
                            seen.add(mk)
                            out.append(mk)
                            nxt.append(mk)
            level = nxt
        return out

    def _recall(self, ctx: _Context, reached: list[Key]) -> Row:
        customers: Rows = []
        stock: Rows = []
        lots = set(reached)
        ctx.load(reached)
        for k in reached:
            node = self._node(ctx, k)
            for m in ctx.moves(k):
                if m["cDocType"] != "SO":
                    continue
                inv = ctx.sold.get(int(m.get("iNo") or 0), {})
                back = m["cType"] == "ADJ"
                customers.append(
                    {
                        **node,
                        "cCustomer": text(inv.get("cCustomer")) or text(m.get("cReason")),
                        "cCustomerName": text(inv.get("cCustomerName")),
                        "cInvoiceNo": text(inv.get("cInvoiceNo")) or text(m.get("cDocNo")),
                        "cType": "credit" if back else "invoice",
                        "dDate": text(m["dDate"])[:10],
                        "dQty": quantity(-abs(number(m["dQty"])) if back else abs(number(m["dQty"]))),
                    }
                )
        for (p, w, loc, lot, serial), b in self._get("stock").balances().items():
            if (p, lot) in lots and abs(b["qty"]) > EPS:
                stock.append(
                    {
                        **self._node(ctx, (p, lot)),
                        "cWarehouse": w,
                        "cLocation": loc,
                        "cSerial": serial,
                        "dQty": quantity(b["qty"]),
                    }
                )
        touching: dict[int, Row] = {}
        for k in reached:
            for o, _q in ctx.used_by(k):
                touching[int(o["iNo"])] = o
            for o, _out in ctx.made_by(k):
                touching[int(o["iNo"])] = o
        orders = [
            {"iOrder": o["iNo"], "cStatus": o["cStatus"], "cProduct": o["cProduct"]}
            for _no, o in sorted(touching.items())
            if o["cStatus"] in OPEN
        ]
        net: dict[str, float] = defaultdict(float)
        for c in customers:
            net[c["cCustomer"]] += number(c["dQty"])
        return {
            "lots": [self._node(ctx, k) for k in reached],
            "customers": customers,
            "iCustomers": sum(1 for q in net.values() if q > EPS),
            "stock": stock,
            "orders": orders,
        }

    @staticmethod
    def _movement(ctx: _Context, m: Row) -> Row:
        inv = ctx.sold.get(int(m.get("iNo") or 0), {})
        return {
            "iNo": m.get("iNo"),
            "dDate": text(m["dDate"])[:10],
            "cType": m["cType"],
            "cDocType": m["cDocType"],
            "cDocNo": text(inv.get("cInvoiceNo")) or text(m.get("cDocNo")),
            "cWarehouse": m["cWarehouse"],
            "cLocation": text(m.get("cLocation")),
            "dQty": m["dQty"],
            "cReason": text(m.get("cReason")),
            "cUser": text(m.get("cUser")),
        }

    # ---------------------------------------------------------- export
    def export(self, product: str, lot: str, lang: str = "en") -> bytes:
        """The trace as a spreadsheet (.xlsx)."""
        from openpyxl import Workbook
        from openpyxl.styles import Font

        t = self.trace(product, lot)
        fr = lang == "fr"
        L = LABELS["fr" if fr else "en"]
        desc = "cDescFR" if fr else "cDescEN"

        def d(n: Row) -> str:
            return text(n.get(desc)) or text(n.get("cDescFR"))

        wb = Workbook()
        sheets: list[tuple[str, list[str], list[list[Any]]]] = []
        summary = [
            [L["product"], t["cProduct"]],
            [L["description"], d(t)],
            [L["lot"], t["cLot"]],
            [L["lot_status"], L["lot_statuses"].get(t["cStatus"], t["cStatus"])],
            [L["lots_reached"], len(t["recall"]["lots"])],
            [L["customers"], t["recall"]["iCustomers"]],
            [L["stock_rows"], len(t["recall"]["stock"])],
            [L["open_orders"], ", ".join(str(o["iOrder"]) for o in t["recall"]["orders"])],
        ]
        origin: list[list[Any]] = []

        def walk_origin(n: Row, level: int) -> None:
            for s in n["sources"]:
                partner = f"{s.get('cSupplier', '')} {s.get('cSupplierName', '')}".strip()
                doc = s.get("cDocNo") or (f"{L['order']} {s['iOrder']}" if s.get("iOrder") else s.get("cDocType", ""))
                origin.append(
                    [
                        level,
                        n["cProduct"],
                        d(n),
                        n["cLot"],
                        n["dExpiry"],
                        L[s["cKind"]],
                        doc,
                        s.get("dDate", ""),
                        partner,
                        s.get("cSupplierLot", ""),
                        s.get("cPO", ""),
                        number(s.get("dQty")),
                        n["cUOM"],
                    ]
                )
            for c in n["inputs"]:
                walk_origin(c, level + 1)

        walk_origin(t["origin"], 0)
        uses: list[list[Any]] = []

        def walk_uses(n: Row, level: int) -> None:
            for o in n["orders"]:
                for out in o["outputs"] or [{"cProduct": o["cProduct"], "cLot": "", "dQtyMade": "", "orders": []}]:
                    uses.append(
                        [
                            level,
                            n["cProduct"],
                            n["cLot"],
                            o["iOrder"],
                            L["status"].get(o["cStatus"], o["cStatus"]),
                            number(o["dQtyUsed"]),
                            out["cProduct"],
                            out["cLot"],
                            number(out.get("dQtyMade")),
                            L["kinds"].get(out.get("cOutputKind") or "main", "") if out.get("cLot") else "",
                        ]
                    )
                    if out.get("orders"):
                        walk_uses(out, level + 1)

        walk_uses(t["uses"], 0)
        customers = [
            [
                c["cCustomer"],
                c["cCustomerName"],
                L[c["cType"]],
                c["cInvoiceNo"],
                c["dDate"],
                c["cProduct"],
                d(c),
                c["cLot"],
                number(c["dQty"]),
                c["cUOM"],
            ]
            for c in t["recall"]["customers"]
        ]
        stock = [
            [
                s["cProduct"],
                d(s),
                s["cLot"],
                s["dExpiry"],
                s["cWarehouse"],
                s["cLocation"],
                number(s["dQty"]),
                s["cUOM"],
            ]
            for s in t["recall"]["stock"]
        ]
        moves = [
            [
                m["iNo"],
                m["dDate"],
                L["mv"].get(m["cType"], m["cType"]),
                (
                    L["doc"].get(m["cDocType"], m["cDocType"])
                    if m["cDocType"] != "SO"
                    else L["credit" if m["cType"] == "ADJ" else "invoice"]
                ),
                m["cDocNo"],
                m["cWarehouse"],
                m["cLocation"],
                number(m["dQty"]),
                m["cReason"],
                m["cUser"],
            ]
            for m in t["movements"]
        ]
        sheets = [
            (L["s_summary"], [L["field"], L["value"]], summary),
            (L["s_origin"], L["h_origin"], origin),
            (L["s_uses"], L["h_uses"], uses),
            (L["s_customers"], L["h_customers"], customers),
            (L["s_stock"], L["h_stock"], stock),
            (L["s_moves"], L["h_moves"], moves),
        ]
        first = True
        for title, head, rows in sheets:
            ws = wb.active if first else wb.create_sheet()
            top = self._logo_rows(ws) if first else 0  # the company logo above the summary
            first = False
            ws.title = title
            ws.append(head)
            for cell in ws[top + 1]:
                cell.font = Font(bold=True)
            for r in rows:
                ws.append(spreadsheet.row(r))  # a typed text never runs as a formula (0014)
            for i, h in enumerate(head, 1):
                width = max([len(str(h))] + [len(str(r[i - 1])) for r in rows if i - 1 < len(r)])
                ws.column_dimensions[ws.cell(1, i).column_letter].width = min(max(width + 2, 8), 50)
            ws.freeze_panes = f"A{top + 2}"
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()

    def _logo_rows(self, ws: Any) -> int:
        """Put the company logo at the top of the sheet; the number of rows it takes (0 without a logo)."""
        png = self.deps["logo"]() if "logo" in self.deps else None
        if not png:
            return 0
        from openpyxl.drawing.image import Image as XlImage

        img = XlImage(io.BytesIO(png))
        scale = min(1.0, 60 / img.height, 240 / img.width)  # 60 px high at most on the sheet
        img.width, img.height = round(img.width * scale), round(img.height * scale)
        rows = img.height // 20 + 2  # a row is 20 px high
        for _ in range(rows):
            ws.append([])
        ws.add_image(img, "A1")
        return rows


LABELS: dict[str, dict[str, Any]] = {
    "en": {
        "product": "Product",
        "description": "Description",
        "lot": "Lot",
        "lot_status": "Lot status",
        "lot_statuses": {
            "released": "Released",
            "on_hold": "On hold",
            "quarantine": "Quarantine",
            "rejected": "Rejected",
        },
        "lots_reached": "Lots made from it (with itself)",
        "customers": "Customers reached",
        "stock_rows": "Stock lines still on hand",
        "open_orders": "Open production orders",
        "order": "Order",
        "reception": "Reception",
        "production": "Production",
        "other": "Other entry",
        "invoice": "Invoice",
        "credit": "Credit note",
        "field": "Field",
        "value": "Value",
        "status": {
            "draft": "Draft",
            "released": "Released",
            "in_progress": "In progress",
            "completed": "Completed",
            "closed": "Closed",
            "cancelled": "Cancelled",
        },
        "mv": {
            "IN": "Receipt",
            "OUT": "Issue",
            "TRF": "Transfer",
            "ADJ": "Adjustment",
            "CNT": "Count",
            "RSV": "Reservation",
            "VAL": "Value adjustment",
        },
        "doc": {
            "MAN": "Manual",
            "PO": "PO",
            "REC": "Reception",
            "INV": "Invoice",
            "CNT": "Count",
            "PROD": "Production",
        },
        "s_summary": "Summary",
        "s_origin": "Origin",
        "s_uses": "Uses",
        "s_customers": "Customers",
        "s_stock": "Stock",
        "s_moves": "Movements",
        "h_origin": [
            "Level",
            "Product",
            "Description",
            "Lot",
            "Expiry",
            "Source",
            "Document",
            "Date",
            "Supplier",
            "Supplier lot",
            "PO",
            "Quantity",
            "Unit",
        ],
        "h_uses": [
            "Level",
            "Product",
            "Lot",
            "Order",
            "Status",
            "Quantity used",
            "Product made",
            "Lot made",
            "Quantity made",
            "Made as",
        ],
        "kinds": {"main": "Product", "coproduct": "Co-product", "byproduct": "By-product"},
        "h_customers": [
            "Customer",
            "Name",
            "Document",
            "Number",
            "Date",
            "Product",
            "Description",
            "Lot",
            "Quantity",
            "Unit",
        ],
        "h_stock": ["Product", "Description", "Lot", "Expiry", "Warehouse", "Location", "Quantity", "Unit"],
        "h_moves": [
            "Movement",
            "Date",
            "Type",
            "Document",
            "Number",
            "Warehouse",
            "Location",
            "Quantity",
            "Reason",
            "User",
        ],
    },
    "fr": {
        "product": "Produit",
        "description": "Description",
        "lot": "Lot",
        "lot_status": "Statut du lot",
        "lot_statuses": {
            "released": "Libéré",
            "on_hold": "En attente",
            "quarantine": "Quarantaine",
            "rejected": "Rejeté",
        },
        "lots_reached": "Lots fabriqués avec (lui compris)",
        "customers": "Clients touchés",
        "stock_rows": "Lignes de stock encore en main",
        "open_orders": "Ordres de fabrication ouverts",
        "order": "Ordre",
        "reception": "Réception",
        "production": "Production",
        "other": "Autre entrée",
        "invoice": "Facture",
        "credit": "Note de crédit",
        "field": "Champ",
        "value": "Valeur",
        "status": {
            "draft": "Brouillon",
            "released": "Lancé",
            "in_progress": "En cours",
            "completed": "Terminé",
            "closed": "Fermé",
            "cancelled": "Annulé",
        },
        "mv": {
            "IN": "Entrée",
            "OUT": "Sortie",
            "TRF": "Transfert",
            "ADJ": "Ajustement",
            "CNT": "Inventaire",
            "RSV": "Réservation",
            "VAL": "Ajustement de valeur",
        },
        "doc": {
            "MAN": "Manuel",
            "PO": "BC",
            "REC": "Réception",
            "INV": "Facture",
            "CNT": "Inventaire",
            "PROD": "Production",
        },
        "s_summary": "Résumé",
        "s_origin": "Origine",
        "s_uses": "Utilisations",
        "s_customers": "Clients",
        "s_stock": "Stock",
        "s_moves": "Mouvements",
        "h_origin": [
            "Niveau",
            "Produit",
            "Description",
            "Lot",
            "Expiration",
            "Source",
            "Document",
            "Date",
            "Fournisseur",
            "Lot fournisseur",
            "BC",
            "Quantité",
            "Unité",
        ],
        "h_uses": [
            "Niveau",
            "Produit",
            "Lot",
            "Ordre",
            "Statut",
            "Quantité utilisée",
            "Produit fabriqué",
            "Lot fabriqué",
            "Quantité fabriquée",
            "Fabriqué comme",
        ],
        "kinds": {"main": "Produit", "coproduct": "Coproduit", "byproduct": "Sous-produit"},
        "h_customers": [
            "Client",
            "Nom",
            "Document",
            "Numéro",
            "Date",
            "Produit",
            "Description",
            "Lot",
            "Quantité",
            "Unité",
        ],
        "h_stock": ["Produit", "Description", "Lot", "Expiration", "Entrepôt", "Emplacement", "Quantité", "Unité"],
        "h_moves": [
            "Mouvement",
            "Date",
            "Type",
            "Document",
            "Numéro",
            "Entrepôt",
            "Emplacement",
            "Quantité",
            "Motif",
            "Utilisateur",
        ],
    },
}
