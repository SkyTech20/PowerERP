"""System module: the screens' files, the dashboard, the lookups, and the demo data life cycle.

DataLifecycle replaces the old "hooks": each module registers the tables it seeds and what to do after a load
or a clear. It is internal (decision 0044, PowerERP is SaaS only): the start-up seeds an empty database (and
ERP_RESEED re-seeds it once, Dockerfile.demo), the onboarding loads the demo data into a new company that holds no
business data yet (seed_company), and the tests use reset() / clear(). The old routes POST /api/reset, POST
/api/clear and GET /api/demo (System settings > Reset demo data / Clear all data) are gone: a company can no longer
empty or replace its data from the screen.
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from pathlib import Path
from typing import Any

from flask import Blueprint, Flask, jsonify, request, send_from_directory

from powererp.container import Container
from powererp.core.errors import AppError, NotFound
from powererp.modules.common.registry import LookupRegistry

STATIC_DIR = Path(__file__).resolve().parent.parent.parent.parent / "static"
# The MIME types the assets route sets itself (a Windows registry can map them wrongly); the others come from
# Python's mimetypes (png, ico...)
ASSET_TYPES = {
    ".js": "text/javascript",
    ".css": "text/css",
    ".svg": "image/svg+xml",
    ".webmanifest": "application/manifest+json",
    ".woff2": "font/woff2",
}

Loader = Callable[[dict], None]


class DataLifecycle:
    """The tables seeded with the demo data. Two kinds:
    - a repository with one key and its seed rows (add): loaded with replace_all, emptied with clear;
    - a custom dataset (add_dataset): keys, a loader of those keys, a clearer and its seed (e.g. the purchase
      orders, rebuilt from two PowerWARE lists).
    after_load / on_clear: what follows a load (e.g. stock balances recalculated from the movements) or a clear.
    has_data: whether any of those tables holds a row (the start-up never seeds over business data).
    clear_to: a reference table that is the same for every company (the units of measure and their general
    conversions: a metre stays a metre): clear() loads its standard rows instead of emptying it, and has_data()
    ignores it; reset loads its demo seed like any other table.
    """

    def __init__(self) -> None:
        self._repos: list[tuple[Any, str]] = []
        self._clear_to: dict[str, Callable[[], list]] = {}
        self._datasets: list[tuple[tuple[str, ...], Loader, Callable[[], None]]] = []
        self._dataset_checks: list[Callable[[], bool]] = []
        self._after_load: list[Loader] = []
        self._on_clear: list[Callable[[], None]] = []
        self._snapshot: dict[str, Any] = {}
        self.scenario = ""
        self._scenarios: tuple[str, ...] = ()
        self._switch: Callable[[str], None] | None = None
        self._stored: Callable[[], str | None] | None = None
        self._rebuild: Callable[[str], dict[str, Any]] | None = None
        self._starter: set[str] = set()
        self._identity: dict[str, tuple[tuple[str, ...], str]] = {}

    def add(self, repo: Any, key: str, rows: list, clear_to: Callable[[], list] | None = None) -> None:
        self._repos.append((repo, key))
        if clear_to is not None:
            self._clear_to[key] = clear_to
        self._snapshot[key] = copy.deepcopy(rows)

    def add_stores(self, triples) -> None:
        """Compatibility with the modules not reorganized yet: [(repo, key, rows), ...]."""
        for repo, key, rows in triples:
            self.add(repo, key, rows)

    def add_dataset(
        self,
        seed: dict[str, Any],
        load: Loader,
        clear: Callable[[], None],
        has_data: Callable[[], bool] | None = None,
    ) -> None:
        """has_data: True when the tables of the dataset hold a row (see has_data())."""
        self._datasets.append((tuple(seed), load, clear))
        self._snapshot.update(copy.deepcopy(seed))
        if has_data is not None:
            self._dataset_checks.append(has_data)

    def starter(self, *keys: str) -> None:
        """The tables a new company gets at its sign-up (the tax codes, the company profile...): has_data(starter=False)
        ignores them, so a company that holds only its starter data is still an empty one for the onboarding."""
        self._starter.update(keys)

    def keep_on_demo(self, key: str, fields: tuple[str, ...], match: str = "cCode") -> None:
        """A table whose rows carry the identity of the company (its name, address, registration numbers): when
        seed_company loads the demo data, these fields keep the company's own values (the row of the same `match`
        before the load), and a demo row the company had no row for gets them blank: the documents of a SaaS company
        never go out under the demo company's name or tax numbers (decision 0044)."""
        if key not in {k for _repo, k in self._repos}:
            raise KeyError(key)
        self._identity[key] = (tuple(fields), match)

    def has_data(self, starter: bool = True) -> bool:
        """True when any table of the life cycle holds a row (count() of the repository, else all()). The
        reference tables (clear_to) do not count: a cleared ERP is still an empty one; starter=False: neither do the
        starter tables of a new company (see starter())."""
        for repo, key in self._repos:
            if key in self._clear_to or (not starter and key in self._starter):
                continue
            count = getattr(repo, "count", None)
            if (count() if callable(count) else len(repo.all())) > 0:
                return True
        return any(check() for check in self._dataset_checks)

    def after_load(self, fn: Loader) -> None:
        self._after_load.append(fn)

    def on_clear(self, fn: Callable[[], None]) -> None:
        self._on_clear.append(fn)

    def keys(self) -> list[str]:
        return [key for _repo, key in self._repos] + [k for keys, _l, _c in self._datasets for k in keys]

    def load(self, data: dict[str, Any]) -> None:
        """Load the keys present in `data` (the demo snapshot, or the JSON of an older database)."""
        for repo, key in self._repos:
            if key in data:
                repo.replace_all(data[key])
        for keys, loader, _clear in self._datasets:
            if any(k in data for k in keys):
                loader(data)
        for fn in self._after_load:
            fn(data)

    def seed(self) -> None:
        self.load(copy.deepcopy(self._snapshot))

    def snapshot(self) -> dict[str, Any]:
        return copy.deepcopy(self._snapshot)

    def use_seed(self, data: dict[str, Any]) -> None:
        """Seed these tables with these rows instead (e.g. the tables after the story of a demo scenario)."""
        known = {key for _repo, key in self._repos}
        for key, rows in data.items():
            if key not in known:
                raise KeyError(key)
            self._snapshot[key] = copy.deepcopy(rows)

    def export(self, keys: tuple[str, ...]) -> dict[str, Any]:
        """The rows of these tables as they are now, in the shape of their seed (what use_seed takes back)."""
        rows = {key: repo.all() for repo, key in self._repos if key in keys}
        missing = set(keys) - set(rows)
        if missing:
            raise KeyError(sorted(missing))
        return rows

    def seed_rows(self, key: str) -> list:
        """A copy of the demo seed of one table ([] when it has none)."""
        return copy.deepcopy(self._snapshot.get(key, []))

    def load_standard(self, extra: dict[str, list] | None = None) -> list[str]:
        """The starter data of a new company (the sign-up, decision 0038 §4), in the current company: the standard rows
        of the reference tables (clear_to: units of measure, currencies, payment terms...) and the rows of `extra`
        for other tables (e.g. the tax codes). No other table is touched and no hook runs. Returns the keys loaded."""
        extra = extra or {}
        done = []
        for repo, key in self._repos:
            if key in self._clear_to:
                repo.replace_all(self._clear_to[key]())
            elif key in extra:
                repo.replace_all(copy.deepcopy(extra[key]))
            else:
                continue
            done.append(key)
        return done

    def replace_snapshot(self, snapshot: dict[str, Any]) -> None:
        self._snapshot = copy.deepcopy(snapshot)

    def scenarios(
        self,
        current: str,
        choices: tuple[str, ...],
        switch: Callable[[str], None],
        stored: Callable[[], str | None] | None = None,
        rebuild: Callable[[str], dict[str, Any]] | None = None,
    ) -> None:
        """The demo scenarios, the current one, and how to switch (it replaces the snapshot and saves the choice).
        stored: the scenario saved in the database (setting demo_scenario); rebuild: the snapshot of a scenario,
        without writing anything. With several processes (gunicorn workers), another one may have switched: see
        sync()."""
        self.scenario, self._scenarios, self._switch = current, tuple(choices), switch
        self._stored, self._rebuild = stored, rebuild

    def sync(self) -> None:
        """Follow a switch made by another process: when the scenario saved in the database is not the one in
        memory, the snapshot of the saved one is rebuilt (the scenario and the snapshot are per process)."""
        if self._stored is None or self._rebuild is None:
            return
        saved = (self._stored() or "").strip().lower()
        if saved and saved != self.scenario and saved in self._scenarios:
            self._snapshot = copy.deepcopy(self._rebuild(saved))
            self.scenario = saved

    @property
    def choices(self) -> tuple[str, ...]:
        return self._scenarios

    def reset(self, scenario: str = "") -> None:
        """Load the demo data again, of another scenario when one is given. When it fails, the snapshot and the
        scenario in memory are put back, like the database (the request is rolled back)."""
        self.sync()
        if scenario and scenario != self.scenario:
            if scenario not in self._scenarios or self._switch is None:
                raise AppError("invalid_choice", "scenario")
            before = (self._snapshot, self.scenario)
            try:
                self._switch(scenario)
                self.scenario = scenario
                self.seed()
            except Exception:
                self._snapshot, self.scenario = before
                raise
            return
        self.seed()

    def seed_company(self) -> None:
        """The demo data of the onboarding, in the current company (decision 0044): only into a company that holds
        no business data yet (409 demo_needs_empty_company otherwise), and the company keeps its identity (the
        fields given to keep_on_demo: name, address, tax registration numbers), not the demo company's."""
        if self.has_data(starter=False):
            raise AppError("demo_needs_empty_company", status=409)
        self.sync()
        data = self.snapshot()
        for key, (fields, match) in self._identity.items():
            repo = next(r for r, k in self._repos if k == key)
            own = {str(row.get(match) or "").upper(): row for row in repo.all()}
            blank = dict.fromkeys(fields, "")
            data[key] = [
                {**row, **{f: own.get(str(row.get(match) or "").upper(), blank).get(f, "") for f in fields}}
                for row in data.get(key, [])
            ]
        self.load(data)

    def clear(self) -> None:
        for fn in self._on_clear:
            fn()
        for _keys, _loader, clear in reversed(self._datasets):
            clear()
        for repo, key in reversed(self._repos):
            if key in self._clear_to:
                repo.replace_all(self._clear_to[key]())
            else:
                repo.clear()


class DashboardRegistry(list):
    """Functions returning the figures of a module for the dashboard (/api/summary)."""

    def register(self, fn: Callable[[], dict]) -> None:
        self.append(fn)

    def summary(self) -> dict:
        return {k: v for fn in self for k, v in fn().items()}


class SalesDashboard:
    """The blocks of GET /api/v1/dashboard/sales (docs/decisions/0046 D3): each module registers its own, with the
    screen whose view shows it. A block the caller may not see is not computed. cCurrency, the company's main
    currency, is always there (`currency`: set by the sales module, which has the company profile)."""

    def __init__(self) -> None:
        self.currency: Callable[[], str] = lambda: "CAD"
        self._blocks: dict[str, tuple[str, Callable[[], dict]]] = {}

    def register(self, name: str, screen: str, fn: Callable[[], dict]) -> None:
        self._blocks[name] = (screen, fn)

    def view(self, can: Callable[[str], bool], readable: Callable[[str], bool]) -> dict[str, Any]:
        """can(permission): the role's; readable(screen): the plan's."""
        blocks = {
            name: fn() for name, (screen, fn) in self._blocks.items() if can(f"{screen}:view") and readable(screen)
        }
        return {"cCurrency": self.currency(), **blocks}


def _blueprint(dashboard: DashboardRegistry, sales: SalesDashboard, lookups: LookupRegistry) -> Blueprint:
    bp = Blueprint("system", __name__)

    @bp.route("/")
    def index():
        return send_from_directory(STATIC_DIR, "index.html")

    @bp.route("/favicon.ico")
    def favicon():
        # browsers ask for it at the root whatever the page links (open: powererp.core.permissions.OPEN_PATHS)
        return send_from_directory(STATIC_DIR / "brand", "favicon.ico", mimetype="image/x-icon")

    @bp.route("/assets/<path:filename>")
    def assets(filename):
        # ES modules need a JavaScript MIME type (some Windows set-ups map .js to text/plain); the web manifest and
        # the font have no type in the mimetypes of Python 3.12 (the Docker image) or on some Windows set-ups
        mimetype = next((t for ext, t in ASSET_TYPES.items() if filename.endswith(ext)), None)
        return send_from_directory(STATIC_DIR, filename, mimetype=mimetype)

    @bp.route("/api/summary")
    def summary():
        """The figures of the screens the user's role may view, of the modules the account's plans open (SaaS)."""
        from powererp.core.entitlements import caller_readable
        from powererp.core.permissions import dashboard_for
        from powererp.core.security import current_can

        return jsonify(dashboard_for(dashboard.summary(), current_can, caller_readable()))

    @bp.route("/api/v1/dashboard/sales")
    def sales_dashboard():
        """The pipeline, the sales and the day of the user: the blocks its role and the company's plan may see."""
        from powererp.core.entitlements import caller_readable
        from powererp.core.security import current_can

        return jsonify(sales.view(current_can, caller_readable()))

    @bp.route("/api/lookups/<kind>")
    def lookup(kind):
        if kind not in lookups:
            raise NotFound()
        rows, limit = lookups.call(kind, request.args)  # the lookups get the query string (lang, cc1...)
        q = (request.args.get("q") or "").strip().lower()
        if q:
            rows = [r for r in rows if q in r["code"].lower() or q in (r["label"] or "").lower()]
        return jsonify(rows if request.args.get("all") else rows[:limit])

    return bp


def register(app: Flask, c: Container) -> None:
    c.register("lifecycle", DataLifecycle())
    dashboard = c.register("dashboard", DashboardRegistry())
    sales = c.register("sales_dashboard", SalesDashboard())
    lookups = c.register("lookups", LookupRegistry())
    app.register_blueprint(_blueprint(dashboard, sales, lookups))
