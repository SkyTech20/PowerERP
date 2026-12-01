"""General ledger module: GL accounts (/api/gl-accounts), cost centers (/api/cost-centers) and projects
(/api/projects).

The two are independent: the account says what the amount is (type asset, liability, equity, revenue or expense),
the cost center says which department (cCC1) or sub-department (cCC1 + cCC2) it is for. A purchase line names both
(AccountingCheck); an account can require a cost center. Lookups gl, cc, cc1 (departments), cc2 (?cc1=: its
sub-departments). Read by SkyAI through getGLaccounts.p (the PowerERP web services, PowerWARE-compatible format:
powererp.integrations.powerware). An account or a cost center still used (purchase and sales lines, products, tax
codes: the references "gl_account" / "cost_center") cannot be deleted (409 in_use).

Projects come from the accounting system too (lookup projects); a project named by a product or a document line
(reference "project") cannot be deleted. LineAccounts fills the empty GL account, cost center and project of the
document lines from their product (docs/decisions/0026, line_accounts.py).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from typing import Any

from flask import Blueprint, Flask, jsonify, request

from powererp import schemas as S
from powererp.container import Container
from powererp.core.errors import AppError, NotFound
from powererp.core.http import json_payload, require
from powererp.core.pagination import paginate_request
from powererp.core.values import text
from powererp.modules.common.forms import RecordForm, Row
from powererp.modules.common.registry import ReferenceRegistry
from powererp.store import Store, store

from . import repository
from .line_accounts import ACCOUNT_FIELDS, USES, fill_empty, product_defaults, split_cost_center

Rows = list[Row]


class GLAccountService:
    """GL accounts: what an amount is (bank, stock, supplier, sale, expense…). The code of a screen URL must match
    exactly; duplicates ignore case. Type empty on create: guessed from the first digit of the code (TYPE_OF_DIGIT)."""

    def __init__(self, repo: Store, references: ReferenceRegistry | None = None):
        self.repo = repo
        self.references = references or ReferenceRegistry()
        self.form = RecordForm(S.GL_ACCOUNT, S.DEFAULTS["gl_accounts"])

    def list(self) -> list[Row]:
        return self.repo.all()

    def get(self, code: str) -> Row:
        row = self.repo.get(code, ci=False)
        if row is None:
            raise NotFound()
        return row

    def find(self, code: str) -> Row | None:
        return self.repo.get(text(code)) if text(code) else None

    def _apply(self, row: Row, payload: Row) -> Row:
        p = dict(payload)
        if "cType" in p and not text(p["cType"]):
            p["cType"] = guess_type(row["cCode"])
        self.form.apply(row, p, skip=("cCode",))
        require(row, "cDesc")
        return row

    def create(self, payload: Row) -> Row:
        require(payload, "cCode", "cDesc")
        code = text(payload["cCode"])
        if self.repo.get(code):
            raise AppError("duplicate", "cCode", 409)
        row = {**self.form.blank(), "cCode": code, "cType": guess_type(code)}
        self._apply(row, payload)
        self.repo.insert(row)
        return row

    def update(self, code: str, payload: Row) -> Row:
        row = self._apply(dict(self.get(code)), payload)
        self.repo.update(row)
        return row

    def delete(self, code: str) -> None:
        row = self.get(code)
        self.references.check("gl_account", row["cCode"])  # purchase lines, products, tax codes
        self.repo.delete(row)

    def lookup(self, args: Mapping[str, str] | None = None) -> tuple[Rows, int]:
        en = _english(args)
        rows = [
            {"code": g["cCode"], "label": (g.get("cDescEN") if en else "") or g["cDesc"]}
            for g in self.repo.all()
            if g.get("lActive", True)
        ]
        return rows, 20


class CostCenterService:
    """Cost centers: who / where the money is spent. A department (cCC1, cCC2 empty) and its sub-departments
    (cCC1 + cCC2); a sub-department needs its department. Not tied to the GL accounts: a purchase line names both."""

    def __init__(self, repo: Store, references: ReferenceRegistry | None = None):
        self.repo = repo
        self.references = references or ReferenceRegistry()
        self.form = RecordForm(S.COST_CENTER, S.DEFAULTS["cost_centers"])

    def list(self) -> list[Row]:
        return self.repo.all()

    def get(self, cc1: str, cc2: str = "") -> Row:
        row = self.repo.get(cc1, cc2 or "", ci=False)
        if row is None:
            raise NotFound()
        return row

    def find(self, cc1: str, cc2: str = "") -> Row | None:
        return self.repo.get(text(cc1), text(cc2)) if text(cc1) else None

    def create(self, payload: Row) -> Row:
        require(payload, "cCC1", "cDesc")
        cc1, cc2 = text(payload["cCC1"]), text(payload.get("cCC2"))
        if self.repo.get(cc1, cc2, ci=False) or self.repo.get(cc1, cc2):
            raise AppError("duplicate", "cCC2" if cc2 else "cCC1", 409)
        if cc2 and self.find(cc1) is None:
            raise AppError("no_department", "cCC1")
        row = {**self.form.blank(), "cCC1": cc1, "cCC2": cc2}
        self.form.apply(row, payload, skip=("cCC1", "cCC2"))
        require(row, "cDesc")
        self.repo.insert(row)
        return row

    def update(self, cc1: str, cc2: str, payload: Row) -> Row:
        row = dict(self.get(cc1, cc2))
        self.form.apply(row, payload, skip=("cCC1", "cCC2"))
        require(row, "cDesc")
        self.repo.update(row)
        return row

    def delete(self, cc1: str, cc2: str) -> None:
        row = self.get(cc1, cc2)
        if not cc2 and any(c["cCC1"].upper() == cc1.upper() and c["cCC2"] for c in self.repo.all()):
            raise AppError("has_sub_departments", status=409)
        self.references.check("cost_center", f"{row['cCC1']}/{row['cCC2']}")  # the purchase lines
        self.repo.delete(row)

    @staticmethod
    def _label(c: Row, en: bool) -> str:
        return ((c.get("cDescEN") if en else "") or c["cDesc"]) if c else ""

    def lookup(self, args: Mapping[str, str] | None = None) -> tuple[Rows, int]:
        en = _english(args)
        rows = [
            {"code": f'{c["cCC1"]}-{c["cCC2"]}' if c["cCC2"] else c["cCC1"], "label": self._label(c, en)}
            for c in self.repo.all()
            if c.get("lActive", True)
        ]
        return rows, 20

    def departments_lookup(self, args: Mapping[str, str] | None = None) -> tuple[Rows, int]:
        """The departments (cCC1) of a purchase line."""
        en = _english(args)
        rows = [
            {"code": c["cCC1"], "label": self._label(c, en)}
            for c in self.repo.all()
            if not c["cCC2"] and c.get("lActive", True)
        ]
        return rows, 50

    def subs_lookup(self, args: Mapping[str, str] | None = None) -> tuple[Rows, int]:
        """The sub-departments (cCC2) of the department given (args cc1, from ?cc1=) of a purchase line."""
        cc1 = text((args or {}).get("cc1")).upper()
        en = _english(args)
        rows = [
            {"code": c["cCC2"], "label": self._label(c, en)}
            for c in self.repo.all()
            if c["cCC2"] and c["cCC1"].upper() == cc1 and c.get("lActive", True)
        ]
        return rows, 200


class ProjectService:
    """Projects (from the accounting system, like the GL accounts): a product and a document line may name one. The
    code of a screen URL must match exactly; duplicates ignore case. An inactive project is no longer proposed."""

    def __init__(self, repo: Store, references: ReferenceRegistry | None = None):
        self.repo = repo
        self.references = references or ReferenceRegistry()
        self.form = RecordForm(S.PROJECT, S.DEFAULTS["projects"])

    def list(self) -> list[Row]:
        return self.repo.all()

    def get(self, code: str) -> Row:
        row = self.repo.get(code, ci=False)
        if row is None:
            raise NotFound()
        return row

    def find(self, code: str) -> Row | None:
        return self.repo.get(text(code)) if text(code) else None

    def create(self, payload: Row) -> Row:
        require(payload, "cCode", "cDesc")
        code = text(payload["cCode"])
        if self.repo.get(code):
            raise AppError("duplicate", "cCode", 409)
        row = {**self.form.blank(), "cCode": code}
        self.form.apply(row, payload, skip=("cCode",))
        require(row, "cDesc")
        self.repo.insert(row)
        return row

    def update(self, code: str, payload: Row) -> Row:
        row = dict(self.get(code))
        self.form.apply(row, payload, skip=("cCode",))
        require(row, "cDesc")
        self.repo.update(row)
        return row

    def delete(self, code: str) -> None:
        row = self.get(code)
        self.references.check("project", row["cCode"])  # products, purchase and sales lines
        self.repo.delete(row)

    def lookup(self, args: Mapping[str, str] | None = None) -> tuple[Rows, int]:
        en = _english(args)
        rows = [
            {"code": p["cCode"], "label": (p.get("cDescEN") if en else "") or p["cDesc"]}
            for p in self.repo.all()
            if p.get("lActive", True)
        ]
        return rows, 20


def _english(args: Mapping[str, str] | None) -> bool:
    """Is the list asked in English (args lang=en, from ?lang=en)? French otherwise."""
    return (args or {}).get("lang") == "en"


def guess_type(code: str) -> str:
    """The usual type of an account of a Canadian chart of accounts, from the first digit of its code."""
    return TYPE_OF_DIGIT.get(text(code)[:1], "expense")


TYPE_OF_DIGIT = {"1": "asset", "2": "liability", "3": "equity", "4": "revenue"}


def normalize_accounts(rows: list[Row]) -> list[Row]:
    return [{**g, "cType": g.get("cType") or guess_type(g["cCode"]), "lActive": g.get("lActive", True)} for g in rows]


def normalize_centers(rows: list[Row]) -> list[Row]:
    return [{**cc, "lActive": cc.get("lActive", True)} for cc in rows]


class _Lookups:
    """The accounts, cost centers, projects and products read for one check or one fill, each code read once
    (ignoring case): a document of many lines costs a constant number of reads per distinct code."""

    def __init__(
        self,
        accounts: GLAccountService,
        centers: CostCenterService,
        projects: ProjectService | None,
        products: Callable[[str], Row | None] | None = None,
        known: Mapping[str, Row] | None = None,
    ):
        self._accounts, self._centers, self._projects, self._products = accounts, centers, projects, products
        self._gl: dict[str, Row | None] = {}
        self._cc: dict[tuple[str, str], Row | None] = {}
        self._pr: dict[str, Row | None] = {}
        # the products the caller already read (e.g. the sales invoice's lines), by code in capitals
        self._prod: dict[str, Row | None] = {k.upper(): v for k, v in (known or {}).items()}

    def account(self, code: str) -> Row | None:
        key = text(code).upper()
        if key not in self._gl:
            self._gl[key] = self._accounts.find(code)
        return self._gl[key]

    def center(self, cc1: str, cc2: str = "") -> Row | None:
        key = (text(cc1).upper(), text(cc2).upper())
        if key not in self._cc:
            self._cc[key] = self._centers.find(cc1, cc2)
        return self._cc[key]

    def project(self, code: str) -> Row | None:
        key = text(code).upper()
        if key not in self._pr:
            self._pr[key] = self._projects.find(code) if self._projects is not None else None
        return self._pr[key]

    def product(self, code: str) -> Row | None:
        key = text(code).upper()
        if key not in self._prod:
            self._prod[key] = self._products(code) if self._products is not None and key else None
        return self._prod[key]

    def canonical(self, ln: Row) -> None:
        """The codes of a line written as their record writes them (a code typed in another case: "prj-1" ->
        "PRJ-1"); a code that does not exist is left as typed (the check refuses it)."""
        gl, cc1, cc2, project = (text(ln.get(f)) for f in ACCOUNT_FIELDS)
        account = self.account(gl) if gl else None
        if account is not None:
            ln["cGL"] = account["cCode"]
        center = self.center(cc1, cc2) if cc1 else None
        if center is not None:
            ln["cCC1"], ln["cCC2"] = center["cCC1"], center["cCC2"]
        found = self.project(project) if project else None
        if found is not None:
            ln["cProject"] = found["cCode"]


def _active(row: Row | None) -> bool:
    return row is not None and bool(row.get("lActive", True))


class AccountingCheck:
    """The GL account, cost center and project of the document lines (receptions, supplier invoices and POs typed on
    the screens, sales invoices and credit notes): they must exist and be active, and an account marked Requires a
    cost center needs one. Empty stays allowed (filled later). A code found in another case is written back as its
    record writes it."""

    def __init__(self, accounts: GLAccountService, centers: CostCenterService, projects: ProjectService | None = None):
        self.accounts = accounts
        self.centers = centers
        self.projects = projects

    def lines(self, lines: list[Row]) -> None:
        look = _Lookups(self.accounts, self.centers, self.projects)
        for i, ln in enumerate(lines, 1):
            if not isinstance(ln, dict):
                continue
            gl, cc1, cc2 = text(ln.get("cGL")), text(ln.get("cCC1")), text(ln.get("cCC2"))
            project = text(ln.get("cProject"))
            if project and self.projects is not None and not _active(look.project(project)):
                raise AppError("unknown_project", "lines", detail=f"{i}: {project}")
            if gl or cc1 or cc2:
                account = look.account(gl) if gl else None
                if gl and not _active(account):
                    raise AppError("unknown_gl", "lines", detail=f"{i}: {gl}")
                if cc2 and not cc1:
                    raise AppError("no_department", "lines", detail=f"{i}: {cc2}")
                if cc1 and not _active(look.center(cc1, cc2)):
                    raise AppError("unknown_cc", "lines", detail=f"{i}: {cc1}{'-' + cc2 if cc2 else ''}")
                if account and account.get("lRequiresCC") and not cc1:
                    raise AppError("cc_required", "lines", detail=f"{i}: {gl}")
            look.canonical(ln)


Sources = Callable[[Row], Iterable[Mapping[str, Any] | None]]


class LineAccounts:
    """The empty GL account, cost center and project of document lines, filled from their product (docs/decisions/
    0026): what a purchase line (use "purchase") or a sales line (use "sales") of the product takes, after the
    `sources` of the line (e.g. the PO line of a reception line). A value on the line is never replaced (a code in
    another case is written as its record writes it).

    Only what the AccountingCheck accepts is filled, written as the record writes it: an account, a cost center or a
    project that does not exist or is inactive is left out, and so is an account that requires a cost center when
    the line has none. So a fill never makes a save fail (the screens), nor a document of SkyAI (whose answers do not
    change)."""

    def __init__(
        self,
        accounts: GLAccountService,
        centers: CostCenterService,
        projects: ProjectService,
        products: Callable[[str], Row | None],
    ):
        self.accounts = accounts
        self.centers = centers
        self.projects = projects
        self.products = products  # code -> product (the products are registered by Inventory, after the ledger)

    def _lookups(self, known: Mapping[str, Row] | None = None) -> _Lookups:
        return _Lookups(self.accounts, self.centers, self.projects, self.products, known)

    @staticmethod
    def _valid(values: Mapping[str, Any], look: _Lookups) -> Row:
        """The account fields of `values` the AccountingCheck accepts, as their records write them (others empty)."""
        out: Row = {f: "" for f in ACCOUNT_FIELDS}
        gl, cc1, cc2, project = (text(values.get(f)) for f in ACCOUNT_FIELDS)
        account = look.account(gl) if gl else None
        if _active(account):
            assert account is not None
            out["cGL"] = account["cCode"]
        center = look.center(cc1, cc2) if cc1 else None
        if _active(center):
            assert center is not None
            out["cCC1"], out["cCC2"] = center["cCC1"], center["cCC2"]
        found = look.project(project) if project else None
        if _active(found):
            assert found is not None
            out["cProject"] = found["cCode"]
        return out

    def _defaults(self, code: str, use: str, look: _Lookups) -> Row:
        product = look.product(code) if text(code) else None
        if product is None:
            return {f: "" for f in ACCOUNT_FIELDS}
        split = lambda value: split_cost_center(value, lambda a, b: look.center(a, b) is not None)  # noqa: E731
        return self._valid(product_defaults(product, use, split), look)

    def defaults(self, product: str, use: str) -> Row:
        """What a line of this product takes (the fields the AccountingCheck would refuse are empty)."""
        if use not in USES:
            raise AppError("invalid_choice", "use")
        return self._defaults(product, use, self._lookups())

    def fill(
        self,
        lines: Iterable[Any],
        product_field: str,
        use: str,
        sources: Sources | None = None,
        products: Mapping[str, Row] | None = None,
    ) -> None:
        """Fill the empty account fields of each line (dicts, changed in place) from its `sources`, then its product
        (`products`: the ones the caller already read, by code). A filled account that requires a cost center is
        taken back when the line still has none. Each code is read once for the whole call."""
        if use not in USES:
            raise AppError("invalid_choice", "use")
        look = self._lookups(products)
        defaults: dict[str, Row] = {}
        for ln in lines:
            if not isinstance(ln, dict):
                continue
            look.canonical(ln)
            code = text(ln.get(product_field)).upper()
            if code and code not in defaults:
                defaults[code] = self._defaults(code, use, look)
            extra = [self._valid(src, look) for src in (sources(ln) if sources is not None else []) if src]
            filled = fill_empty(ln, [*extra, defaults.get(code)])
            if "cGL" in filled and not text(ln.get("cCC1")):
                account = look.account(filled["cGL"])
                if account is not None and account.get("lRequiresCC"):
                    ln["cGL"] = ""


def _blueprint(accounts: GLAccountService, centers: CostCenterService, projects: ProjectService) -> Blueprint:
    bp = Blueprint("ledger", __name__)

    @bp.route("/api/gl-accounts", methods=["GET", "POST"])
    def gl_collection():
        if request.method == "GET":
            return jsonify(paginate_request(accounts.list(), ("cCode", "cDesc", "cDescEN")))
        return jsonify(accounts.create(json_payload())), 201

    @bp.route("/api/gl-accounts/<code>", methods=["GET", "PUT", "DELETE"])
    def gl_item(code):
        if request.method == "GET":
            return jsonify(accounts.get(code))
        if request.method == "DELETE":
            accounts.delete(code)
            return jsonify({"ok": True})
        accounts.get(code)  # 404 before validating the body
        return jsonify(accounts.update(code, json_payload()))

    @bp.route("/api/cost-centers", methods=["GET", "POST"])
    def cc_collection():
        if request.method == "GET":
            return jsonify(paginate_request(centers.list(), ("cCC1", "cCC2", "cDesc", "cDescEN")))
        return jsonify(centers.create(json_payload())), 201

    @bp.route("/api/cost-centers/<cc1>", defaults={"cc2": ""}, methods=["GET", "PUT", "DELETE"])
    @bp.route("/api/cost-centers/<cc1>/<cc2>", methods=["GET", "PUT", "DELETE"])
    def cc_item(cc1, cc2):
        if request.method == "GET":
            return jsonify(centers.get(cc1, cc2))
        if request.method == "DELETE":
            centers.delete(cc1, cc2)
            return jsonify({"ok": True})
        centers.get(cc1, cc2)
        return jsonify(centers.update(cc1, cc2, json_payload()))

    @bp.route("/api/projects", methods=["GET", "POST"])
    def projects_collection():
        if request.method == "GET":
            return jsonify(paginate_request(projects.list(), ("cCode", "cDesc", "cDescEN")))
        return jsonify(projects.create(json_payload())), 201

    @bp.route("/api/projects/<code>", methods=["GET", "PUT", "DELETE"])
    def projects_item(code):
        if request.method == "GET":
            return jsonify(projects.get(code))
        if request.method == "DELETE":
            projects.delete(code)
            return jsonify({"ok": True})
        projects.get(code)  # 404 before validating the body
        return jsonify(projects.update(code, json_payload()))

    return bp


def register(app: Flask, c: Container, seed: dict) -> None:
    references = c.get("references")
    accounts = c.register("gl_accounts", GLAccountService(store("gl_accounts"), references))
    centers = c.register("cost_centers", CostCenterService(store("cost_centers"), references))
    projects = c.register("projects", ProjectService(store("projects"), references))
    references.register("gl_account", repository.gl_account_used)  # purchase and sales lines, products
    references.register("cost_center", lambda key: repository.cost_center_used(*key.split("/", 1)))
    references.register("project", repository.project_used)  # purchase and sales lines, products
    app.register_blueprint(_blueprint(accounts, centers, projects))
    c.register("accounting_check", AccountingCheck(accounts, centers, projects))
    # the empty accounts of the document lines, from their product (decision 0026); the products are registered by
    # Inventory, after the ledger: read when a line is filled
    c.register("line_accounts", LineAccounts(accounts, centers, projects, lambda code: c.get("products").find(code)))
    c.get("lookups").register("gl", accounts.lookup)
    c.get("lookups").register("cc", centers.lookup)
    c.get("lookups").register("cc1", centers.departments_lookup)
    c.get("lookups").register("cc2", centers.subs_lookup)
    c.get("lookups").register("projects", projects.lookup)
    c.get("dashboard").register(lambda: {"glAccounts": accounts.repo.count(), "costCenters": centers.repo.count()})
    lifecycle = c.get("lifecycle")
    lifecycle.add(accounts.repo, "gl", normalize_accounts(seed.get("gl_ttGL_data", [])))
    lifecycle.add(centers.repo, "cc", normalize_centers(seed.get("gl_ttCC_data", [])))
    lifecycle.add(projects.repo, "projects", seed.get("projects", []))

    def complete(data: dict) -> None:
        """Rows of a seed or of an older backup without type / active: guessed type, active; without projects: one
        per project of its products."""
        if any("cType" not in g or "lActive" not in g for g in data.get("gl") or []):
            accounts.repo.replace_all(normalize_accounts(data["gl"]))
        if any("lActive" not in cc for cc in data.get("cc") or []):
            centers.repo.replace_all(normalize_centers(data["cc"]))
        if "projects" not in data:  # data of before the projects (decision 0026): the projects of its products
            known = {text(p["cCode"]).upper() for p in projects.repo.all()}
            for code in sorted({text(p.get("cProject")) for p in store("products").all(lines=False)} - {""}):
                if code.upper() not in known:
                    known.add(code.upper())
                    projects.repo.insert({**projects.form.blank(), "cCode": code, "cDesc": code, "lActive": True})

    lifecycle.after_load(complete)
