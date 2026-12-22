"""System module: the screens' files, the dashboard, the lookups, and the demo data life cycle (reset / clear).

DataLifecycle replaces the old "hooks": each module registers the tables it seeds and what to do after a load
or a clear; /api/reset loads the demo data again, /api/clear empties the business data (the reference tables that
are the same for every company, such as the units of measure, go back to their standard rows).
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

    def has_data(self) -> bool:
        """True when any table of the life cycle holds a row (count() of the repository, else all()). The
        reference tables (clear_to) do not count: a cleared ERP is still an empty one."""
        for repo, key in self._repos:
            if key in self._clear_to:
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


def _blueprint(lifecycle: DataLifecycle, dashboard: DashboardRegistry, lookups: LookupRegistry) -> Blueprint:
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

    @bp.route("/api/lookups/<kind>")
    def lookup(kind):
        if kind not in lookups:
            raise NotFound()
        rows, limit = lookups.call(kind, request.args)  # the lookups get the query string (lang, cc1...)
        q = (request.args.get("q") or "").strip().lower()
        if q:
            rows = [r for r in rows if q in r["code"].lower() or q in (r["label"] or "").lower()]
        return jsonify(rows if request.args.get("all") else rows[:limit])

    @bp.route("/api/demo")
    def demo():
        lifecycle.sync()  # another worker may have switched the scenario
        return jsonify({"scenario": lifecycle.scenario, "scenarios": list(lifecycle.choices)})

    @bp.route("/api/reset", methods=["POST"])
    def reset():
        """Load the demo data again; {"scenario": "purchasing" | "manufacturing"} switches to another one."""
        body = request.get_json(silent=True) or {}
        lifecycle.reset(str(body.get("scenario") or "").strip().lower())
        return jsonify({"ok": True, "scenario": lifecycle.scenario})

    @bp.route("/api/clear", methods=["POST"])
    def clear():
        """Empty the business tables (for demos that start from a blank ERP); the units of measure and their
        conversions go back to the standard list (the ones a company added are dropped). /api/reset brings the demo data back.
        """
        lifecycle.clear()
        return jsonify({"ok": True})

    return bp


def register(app: Flask, c: Container) -> None:
    lifecycle = c.register("lifecycle", DataLifecycle())
    dashboard = c.register("dashboard", DashboardRegistry())
    lookups = c.register("lookups", LookupRegistry())
    app.register_blueprint(_blueprint(lifecycle, dashboard, lookups))
