"""The API documentation (docs/decisions/0036): the OpenAPI 3.1 document of the whole API, the Postman collection
and environment built from it, served to administrators (and shown by the page #/api-docs, which has no menu entry).

  GET /api/admin/api-docs/openapi.json                 the OpenAPI document
  GET /api/admin/api-docs/postman-collection.json      the Postman collection (v2.1), a download
  GET /api/admin/api-docs/postman-environment.json     the Postman environment template, a download

The administrator role only (permissions.ADMIN_ENDPOINTS): a signed-in administrator and an Agent Key (an
administrator); ERP_API_KEY and the other roles get 403.

The document is generated from the code (builder.py: the url_map, the permissions, the CRUD field schemas) and the
hand-written Ops of powererp/apidocs/areas. The OpenAPI document and the Postman environment are committed in
docs/api/ (python -m powererp.apidocs export docs/api, which needs no database); the Postman collection (about 1 MB,
generated from the document) is not: download it from the page or export it with --postman-collection.
tests/test_apidocs.py fails when a route is not documented, when the docs name a route that does not exist, or when
the committed copies differ from what the code generates.
"""

from __future__ import annotations

import json
from typing import Any

from flask import Blueprint, Flask, Response

from powererp.container import Container
from powererp.modules.common.crud import CrudService

from .areas import areas
from .builder import Crud, Route, build_openapi, counts
from .postman import build_collection, build_environment

__all__ = ["COMMITTED", "DOCUMENTED_PREFIXES", "FILES", "build_all", "counts", "dumps", "register", "routes_of"]

DOCUMENTED_PREFIXES = ("/api/", "/cgi-bin/")  # not the page, its files (/assets/) nor the favicon
FILES = {
    "openapi": "openapi.json",
    "collection": "powererp.postman_collection.json",
    "environment": "powererp.postman_environment.json",
}
COMMITTED = ("openapi", "environment")  # in docs/api/; the collection is generated on demand (decision 0036)


def _crud_of(view: Any) -> Crud | None:
    """The CrudService (and its searched fields) of a route made by register_crud_routes (view.crud_service,
    view.crud_search)."""
    service = getattr(view, "crud_service", None)
    if not isinstance(service, CrudService):
        return None
    search = getattr(view, "crud_search", ())
    return Crud(
        keys=tuple(service.keys),
        schema=dict(service.form.schema),
        lines=dict(service.line_form.schema) if service.line_form is not None else None,
        children={k: dict(f.schema) for k, f in service.child_forms.items()},
        search=tuple(search),
        readonly=tuple(service.readonly),
    )


def routes_of(app: Flask) -> list[Route]:
    """Every route + method of the API (under /api/ and /cgi-bin/), in the order of the url_map."""
    out = []
    for rule in app.url_map.iter_rules():
        if not rule.rule.startswith(DOCUMENTED_PREFIXES):
            continue
        crud = _crud_of(app.view_functions[rule.endpoint])
        for method in sorted((rule.methods or set()) - {"HEAD", "OPTIONS"}):
            out.append(Route(rule.rule, method, rule.endpoint, crud))
    return out


def build_all(app: Flask) -> dict[str, dict[str, Any]]:
    """{"openapi", "collection", "environment"}: the three documents, generated from the app."""
    spec = build_openapi(routes_of(app), areas())
    return {"openapi": spec, "collection": build_collection(spec), "environment": build_environment()}


def dumps(doc: Any) -> str:
    """The text of a committed copy (stable: same input, same bytes; indent 1 keeps the files small)."""
    return json.dumps(doc, indent=1, ensure_ascii=False) + "\n"


def register(app: Flask, c: Container) -> None:
    built: dict[str, dict[str, Any]] = {}

    def docs() -> dict[str, dict[str, Any]]:
        if not built:  # once per process: the routes do not change while it runs
            built.update(build_all(app))
        return built

    def download(kind: str) -> Response:
        return Response(
            dumps(docs()[kind]),
            mimetype="application/json",
            headers={"Content-Disposition": f'attachment; filename="{FILES[kind]}"'},
        )

    bp = Blueprint("apidocs", __name__)

    @bp.route("/api/admin/api-docs/openapi.json")
    def api_docs_openapi():
        # the text of the committed copy (jsonify would sort the keys: the operations keep the order of the areas)
        return Response(dumps(docs()["openapi"]), mimetype="application/json")

    @bp.route("/api/admin/api-docs/postman-collection.json")
    def api_docs_postman_collection():
        return download("collection")

    @bp.route("/api/admin/api-docs/postman-environment.json")
    def api_docs_postman_environment():
        return download("environment")

    app.register_blueprint(bp)
