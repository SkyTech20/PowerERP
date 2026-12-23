"""The API documentation (docs/decisions/0036): every route of the API is documented and the documentation names no
route that does not exist, the committed copies in docs/api/ are what the code generates, every error code is in the
catalogue, and the documents are served to administrators only."""

import ast
import json
import re
from pathlib import Path

import pytest
from conftest import API_KEY
from test_agent_keys import agent, make_key

from powererp.apidocs import COMMITTED, FILES, build_all, routes_of
from powererp.apidocs.areas import areas
from powererp.apidocs.areas.admin import LOOKUP_KINDS
from powererp.apidocs.builder import PW_GROUP, Route, access_of, build_openapi, parse_error
from powererp.apidocs.errors import ERRORS
from powererp.container import container_of
from powererp.core import permissions
from powererp.core.errors import BAD_REQUEST_CODES
from powererp.factory import routes_app
from powererp.modules import auth

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs" / "api"
URL = "/api/admin/api-docs/openapi.json"
ERROR_CLASSES = ("AppError", "AuthError", "BackupError")
FAKE_KEY = "perp_ak_EXAMPLEkeyEXAMPLEkeyEXAMPLEkeyEXAMPLEkeyEXA"


@pytest.fixture(scope="module")
def docs(app):
    return build_all(app)


def test_every_route_is_documented_and_every_operation_is_a_route(app):
    routes = {r.key for r in routes_of(app)}
    ops = {op.key for a in areas() for op in a.ops}
    assert sorted(routes - ops) == [], "routes without documentation: add an Op in powererp/apidocs/areas"
    assert sorted(ops - routes) == [], "documented routes that do not exist: remove or fix the Op"
    assert len(routes) > 250
    assert not any(k.split(" ", 1)[1].startswith(("/assets", "/favicon")) or k.endswith(" /") for k in routes)


def test_the_drift_check_names_the_missing_and_unknown_routes(app):
    routes = routes_of(app) + [Route("/api/new-thing", "GET", "system.summary")]
    with pytest.raises(ValueError, match=r"undocumented \['GET /api/new-thing'\]"):
        build_openapi(routes, areas())
    with pytest.raises(ValueError, match=r"unknown \['GET /api/health'\]"):
        build_openapi([r for r in routes_of(app) if r.key != "GET /api/health"], areas())


def test_the_committed_copies_are_what_the_code_generates(docs):
    for kind in COMMITTED:
        name = FILES[kind]
        committed = json.loads((DOCS / name).read_text(encoding="utf-8"))
        assert committed == docs[kind], f"docs/api/{name} is out of date: python -m powererp.apidocs export docs/api"
    # the Postman collection (about 1 MB) is generated on demand, never committed (decision 0036)
    assert not (DOCS / FILES["collection"]).exists()


def test_the_export_reads_the_same_routes_without_a_database(app):
    """python -m powererp.apidocs export uses factory.routes_app: no connection, no migration, no seed."""
    assert [r.key for r in routes_of(routes_app())] == [r.key for r in routes_of(app)]


def test_the_document_is_openapi_3_1_with_both_groups(docs):
    spec = docs["openapi"]
    assert spec["openapi"] == "3.1.0"
    assert set(spec["components"]["securitySchemes"]) == {"AgentKey", "ApiKey", "Session", "Csrf"}
    groups = {g["name"]: g["tags"] for g in spec["x-tagGroups"]}
    assert list(groups) == ["PowerERP API", PW_GROUP]
    pw_paths = [p for p in spec["paths"] if p.startswith("/cgi-bin/")]
    assert len(pw_paths) == 10
    for p in pw_paths:  # the PowerWARE contract: a key, never the session
        for op in spec["paths"][p].values():
            assert op["tags"][0] in groups[PW_GROUP]
            assert op["security"] == [{"ApiKey": []}, {"AgentKey": []}]
    ids = [op["operationId"] for item in spec["paths"].values() for op in item.values()]
    assert len(ids) == len(set(ids))


def test_each_operation_says_who_may_call_it(docs):
    paths = docs["openapi"]["paths"]
    assert paths["/api/admin/agent-keys"]["post"]["x-powererp-access"]["agentKey"].startswith("refused: 403")
    users = paths["/api/users"]["get"]["x-powererp-access"]
    assert users["agentKey"].startswith("allowed") and users["apiKey"].startswith("refused: 403")
    po = paths["/api/purchase-orders"]["post"]
    assert po["x-powererp-permissions"] == ["pur.po:create"]
    assert {"Session": [], "Csrf": []} in po["security"] and {"ApiKey": []} in po["security"]
    assert paths["/api/health"]["get"]["security"] == [{}]
    action = paths["/api/production-orders/{no}/{action}"]["post"]
    assert action["parameters"][1]["schema"]["enum"][0] == "release"
    assert any(p.startswith("prod.orders:release") for p in action["x-powererp-permissions"])


def test_access_of_raises_for_an_endpoint_without_a_rule():
    with pytest.raises(ValueError, match="no access rule"):
        access_of(Route("/api/secret", "GET", "nowhere.secret"))


def _codes_raised():
    """The error codes the code can answer: the first argument of AppError / AuthError / BackupError, the codes of the
    problem lists (shop floor, sales) and of the refusal helpers (stock destinations, personal data)."""
    found = {}
    for path in (ROOT / "powererp").rglob("*.py"):
        if "apidocs" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                name = getattr(node.func, "id", None) or getattr(node.func, "attr", "")
                args = [a.value for a in node.args if isinstance(a, ast.Constant) and isinstance(a.value, str)]
                if name in ERROR_CLASSES and node.args and isinstance(node.args[0], ast.Constant):
                    found.setdefault(node.args[0].value, str(path.relative_to(ROOT)))
                elif "problem" in name.lower():
                    for a in args:
                        if a and a.replace("_", "").isalpha() and a.islower():
                            found.setdefault(a, str(path.relative_to(ROOT)))
            if isinstance(node, ast.FunctionDef) and ("refusal" in node.name or node.name == "shortage_code"):
                for ret in (n for n in ast.walk(node) if isinstance(n, ast.Return) and n.value is not None):
                    value = ret.value.elts[0] if isinstance(ret.value, ast.Tuple) else ret.value
                    for v in (value.body, value.orelse) if isinstance(value, ast.IfExp) else (value,):
                        if isinstance(v, ast.Constant) and isinstance(v.value, str):
                            found.setdefault(v.value, str(path.relative_to(ROOT)))
    return found


def test_every_error_code_of_the_code_is_in_the_catalogue():
    found = _codes_raised()
    assert len(found) > 100
    missing = {code: where for code, where in found.items() if code not in ERRORS}
    assert missing == {}, "add these codes to powererp/apidocs/errors.py"


def test_the_errors_of_the_operations_are_in_the_catalogue():
    for a in areas():
        for op in a.ops:
            for spec in op.errors:
                status, code, _field = parse_error(spec)
                assert code in ERRORS, f"{op.key}: {spec}"
                assert 400 <= status < 600, f"{op.key}: {spec}"


def test_the_examples_redact_the_secrets(docs):
    text = json.dumps(docs, ensure_ascii=False)
    created = docs["openapi"]["paths"]["/api/admin/agent-keys"]["post"]["responses"]["201"]
    key = created["content"]["application/json"]["example"]["key"]
    assert key == FAKE_KEY and len(key) == len("perp_ak_") + 43  # a made-up key of the right shape
    assert set(re.findall(r"perp_ak_[A-Za-z0-9_-]{20,}", text)) == {FAKE_KEY}
    assert "admin-test-pw" not in text and "Docs-admin" not in text


def test_the_postman_collection_has_a_folder_per_tag_and_the_powerware_folder(docs):
    spec, col = docs["openapi"], docs["collection"]
    assert col["info"]["schema"].endswith("/v2.1.0/collection.json")
    assert col["auth"]["type"] == "bearer" and col["auth"]["bearer"][0]["value"] == "{{agent_key}}"
    assert {"key": "base_url", "value": "http://localhost:5050", "type": "string"} in col["variable"]
    names = [f["name"] for f in col["item"]]
    assert names[-1] == PW_GROUP and names[0] == "Authentication"
    pw = col["item"][-1]
    assert pw["auth"]["type"] == "apikey" and "{{api_key}}" in json.dumps(pw["auth"])
    assert "Agent Key" in pw["description"]
    requests = [r for f in col["item"] for r in f["item"]]
    assert len(requests) == sum(len(item) for item in spec["paths"].values())
    assert all(r["request"]["url"]["raw"].startswith("{{base_url}}/") for r in requests)
    login = next(r for r in requests if r["name"] == "Sign in")
    assert login["request"]["auth"] == {"type": "noauth"} and login["response"][0]["code"] == 200
    env = {v["key"]: v for v in docs["environment"]["values"]}
    assert env["base_url"]["value"] == "http://localhost:5050"
    assert env["agent_key"]["value"] == "" and env["api_key"]["value"] == ""


def test_the_documents_are_served_to_administrators_only(app, admin, anon, client, login):
    r = admin.get(URL)
    assert r.status_code == 200 and r.mimetype == "application/json"
    spec = r.get_json()
    assert spec["openapi"] == "3.1.0" and list(spec["paths"])[0] == "/api/health"  # the order of the areas, not sorted
    for name in ("postman-collection", "postman-environment"):
        r = admin.get(f"/api/admin/api-docs/{name}.json")
        assert r.status_code == 200 and "attachment" in r.headers["Content-Disposition"]
    key = make_key(admin, "docs-reader")
    assert agent(app, key["key"]).get(URL).status_code == 200
    assert anon.get(URL).status_code == 401
    assert client.get(URL).status_code == 403  # ERP_API_KEY is not an administrator
    assert app.test_client().get(URL, headers={"X-API-Key": API_KEY}).get_json() == {"error": "forbidden"}
    assert login(["pur.po:view"]).get(URL).status_code == 403


def test_the_help_page_opens_from_the_screen_but_is_not_listed(admin, login):
    """The screen has no menu entry (#/api-docs, typed by hand): its help opens from its "?", but the contents and
    the search of the Help never list it. Administrators only."""
    screens = [s["screen"] for s in admin.get("/api/help/toc").get_json()["screens"]]
    assert "apiDocs" not in screens and "admin.users" in screens
    page = admin.get("/api/help/page/apiDocs?lang=fr")
    assert page.status_code == 200 and page.get_json()["items"][0]["title"] == "Documentation de l'API"
    assert admin.get("/api/help/item/apiDocs.search").status_code == 200
    hits = admin.get("/api/help/search?q=postman").get_json()["items"]
    assert not [h for h in hits if h["screen"] == "apiDocs"]
    other = login(["pur.po:view"])
    assert other.get("/api/help/page/apiDocs").status_code == 404
    assert other.get("/api/help/item/apiDocs.search").status_code == 404


# ------------------------------------------------------------------ each module's errors are on its operations
BACKUP_STATUS = {"backup_running": 409, "backup_failed": 500, "pg_dump_missing": 500}
# (package, code, status) raised where the check cannot place it on the package's own routes, and why. Each one must
# still be documented on some operation (except the unreachable ones, marked None).
CROSS_PACKAGE = {
    ("powererp.modules.auth", "bad_signature", 422): "AuthService.signer: the second signature of a production record",
    ("powererp.modules.ledger", "cc_required", 422): "AccountingCheck: the lines of the purchasing documents",
    ("powererp.modules.ledger", "unknown_cc", 422): "AccountingCheck: the lines of the purchasing documents",
    ("powererp.modules.ledger", "unknown_gl", 422): "AccountingCheck: the lines of the purchasing documents",
    ("powererp.modules.ledger", "unknown_project", 422): "AccountingCheck: the lines of the purchasing documents",
    ("powererp.modules.ledger", "invalid_choice", 422): None,  # LineAccounts.defaults: called by no route
    # ProductService.for_new_line: the archive check of the lines of the quotes and orders (decision 0041 §3)
    ("powererp.modules.inventory", "inactive", 422): "ProductService.for_new_line: new lines of the sales documents",
    # the usage meters and count limits (decision 0040 §6): raised by the usage service inside the write of another
    # module (the post of a sales invoice, the save of a customer, a new lead)
    ("powererp.modules.usage", "quota_exhausted", 409): "UsageService.consume: the post of a sales invoice",
    ("powererp.modules.usage", "limit_reached", 409): "UsageService.check_limit: customers' contacts, new leads",
    ("powererp.modules.usage", "not_reserved", 409): None,  # UsageService.finalize: the Maestro runs (no route yet)
    ("powererp.modules.usage", "invalid_value", 422): None,  # UsageService: a request id given by the code
    # the public quote link /q/<token> (decision 0041 §4.5): a page outside /api/, not in the API documentation
    ("powererp.modules.sales", "link_invalid", 404): None,
    # DataLifecycle (decision 0044): seed_company is the onboarding's demo first session (PUT
    # /api/account/onboarding/first_session); reset(scenario) is called by no route (start-up, tests)
    ("powererp.modules.system", "demo_needs_empty_company", 409): "DataLifecycle.seed_company: the onboarding's demo",
    ("powererp.modules.system", "invalid_choice", 422): None,
}


def _package(parts):
    """powererp.modules.<x> / powererp.integrations.<x> of a module path, else None (core: shared by all)."""
    return ".".join(parts[:3]) if len(parts) > 2 and parts[1] in ("modules", "integrations") else None


def _raised_pairs():
    """{(package, code, status): "file:line"} of the literal raises of AppError / AuthError / BackupError."""
    found = {}
    for path in (ROOT / "powererp").rglob("*.py"):
        parts = path.relative_to(ROOT).with_suffix("").parts
        pkg = _package(parts)
        if pkg is None:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            name = getattr(node.func, "id", None) or getattr(node.func, "attr", "")
            first = node.args[0] if node.args else None
            if name not in ERROR_CLASSES or not (isinstance(first, ast.Constant) and isinstance(first.value, str)):
                continue
            status_arg = {k.arg: k.value for k in node.keywords}.get("status") or (
                node.args[2] if len(node.args) > 2 else None
            )
            if status_arg is None:
                default = 400 if first.value in BAD_REQUEST_CODES else 422  # AppError's default (decision 0042)
                status = BACKUP_STATUS.get(first.value, 422) if name == "BackupError" else default
            elif isinstance(status_arg, ast.Constant) and isinstance(status_arg.value, int):
                status = status_arg.value
            else:
                continue  # a computed status: not checked here
            found.setdefault((pkg, first.value, status), f"{path.relative_to(ROOT)}:{node.lineno}")
    return found


def _documented_pairs(app, spec):
    """{package: {(code, status)}} of the errors each package's operations document (CRUD routes: the package of
    their service)."""
    shared = spec["components"]["responses"]
    out = {}
    for item in spec["paths"].values():
        for op in item.values():
            view = app.view_functions[op["x-powererp-endpoint"]]
            owner = getattr(view, "crud_service", None)
            pkg = _package((type(owner).__module__ if owner is not None else view.__module__).split("."))
            for status, resp in op["responses"].items():
                resp = shared[resp["$ref"].split("/")[-1]] if "$ref" in resp else resp
                for content in resp.get("content", {}).values():
                    values = [content.get("example"), *(e.get("value") for e in content.get("examples", {}).values())]
                    for v in values:
                        if isinstance(v, dict) and "error" in v:
                            out.setdefault(pkg, set()).add((v["error"], int(status)))
    return out


def test_each_error_a_module_raises_is_documented_with_its_status_on_its_routes(app, docs):
    documented = _documented_pairs(app, docs["openapi"])
    anywhere = set().union(*documented.values())
    missing = {}
    for (pkg, code, status), where in _raised_pairs().items():
        if (pkg, code, status) in CROSS_PACKAGE:
            if CROSS_PACKAGE[(pkg, code, status)] is not None and (code, status) not in anywhere:
                missing[(pkg, code, status)] = where
            continue
        own = anywhere if pkg == "powererp.modules.common" else documented.get(pkg, set())  # common: every CRUD
        if (code, status) not in own:
            missing[(pkg, code, status)] = where
    assert missing == {}, "document these errors (with this status) on the operations of their module"


def test_every_route_whose_permission_depends_on_a_path_part_lists_its_values(app):
    ops = {op.key: op for a in areas() for op in a.ops}
    for route in routes_of(app):
        rules = permissions._RULES.get(route.endpoint, [])
        if any(callable(rule) for _screen, rule in rules):
            assert ops[route.key].path_enums, f"{route.key}: give path_enums (the permission depends on the path)"


def test_the_lookup_kinds_are_the_lists_the_server_registers(app, docs):
    registered = set(container_of(app).get("lookups"))
    assert set(LOOKUP_KINDS) == registered
    param = docs["openapi"]["paths"]["/api/lookups/{kind}"]["get"]["parameters"][0]
    assert param["schema"]["enum"] == sorted(registered)


def test_the_open_paths_and_the_own_account_routes_come_from_permissions(app, docs, admin, client):
    """The guard and the documentation read the same sets: a new open path or own-account route cannot be documented
    as open to the keys by mistake."""
    assert auth.OPEN_PATHS is permissions.OPEN_PATHS
    paths = docs["openapi"]["paths"]
    for route in routes_of(app):
        op = next(o for o in paths.values() for o in o.values() if o["x-powererp-endpoint"] == route.endpoint)
        a = op["x-powererp-access"]
        if route.endpoint in permissions.PERSON_ENDPOINTS:
            assert a["agentKey"].startswith("refused") and a["apiKey"].startswith("refused"), route.key
        elif route.rule in permissions.OPEN_PATHS:
            assert op["security"] == [{}], route.key
    key = make_key(admin, "no-person")
    for c in (client, agent(app, key["key"])):
        assert c.post("/api/auth/lang", json={"lang": "fr"}).status_code == 401
        assert c.post("/api/auth/password", json={"current": "x", "password": "y"}).status_code == 401


def test_a_declared_500_is_kept_and_the_429_header_only_with_rate_limited(docs):
    paths = docs["openapi"]["paths"]
    run = paths["/api/admin/backup/run"]["post"]["responses"]["500"]
    codes = set(run["content"]["application/json"]["examples"])
    assert {"pg_dump_missing", "backup_failed", "server_error"} <= codes
    pw = next(v for k, v in paths.items() if k.endswith("/getPODetails.p"))["get"]["responses"]["500"]
    assert pw["content"]["application/json"]["example"]["error"].startswith("Erreur lors de")
    assert "application/xml" in pw["content"]  # an error outside the service: the XML ttError
    shared = docs["openapi"]["components"]["responses"]
    assert "headers" in shared["RateLimited"] and "headers" not in shared["TooManyAttempts"]
    login = paths["/api/auth/login"]["post"]["responses"]["429"]
    assert login == {"$ref": "#/components/responses/TooManyAttempts"}
