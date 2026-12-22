"""The OpenAPI 3.1 document of the API, generated from the routes of the app and the hand-written Ops (decision 0036).

From the code: the paths, methods and path parameters (Route, read from the Flask url_map by powererp.apidocs), who
may call each route (powererp/core/permissions.py and the guard of powererp/modules/auth: access_of), and the request
fields of the CRUD routes (the field schema of their CrudService). From the Ops (powererp/apidocs/areas): the texts,
query parameters, examples and errors. No Flask here: build_openapi() works on plain data, so a test can call it.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from http import HTTPStatus
from typing import Any

from powererp.core import permissions

from .errors import ERRORS, EXAMPLE_DETAIL, catalogue, status_of
from .guide import TITLE, guide_markdown
from .model import JSON, XML, Area, Op

OPENAPI_VERSION = "3.1.0"
API_VERSION = "1.0"
PW_GROUP = "PowerWARE-compatible services (SkyAI)"
API_GROUP = "PowerERP API"
WRITES = ("POST", "PUT", "PATCH", "DELETE")
ACCESS_MARK = "\n\n**Access**"  # the end of the description written by hand; the access table follows
BINARY = ("application/octet-stream", "image/png", "text/csv", "application/vnd.openxmlformats")
KIND_SCHEMA: dict[str, dict[str, Any]] = {
    "s": {"type": "string"},
    "d": {"type": ["string", "number"], "description": 'a decimal number, answered as text ("12.50")'},
    "i": {"type": "integer"},
    "b": {"type": "boolean"},
    "date": {"type": "string", "format": "date"},
}
ARG = re.compile(r"<(?:(\w+):)?(\w+)>")


@dataclass(frozen=True)
class Crud:
    """What a CRUD route's service says about its records (powererp.modules.common.crud.CrudService)."""

    keys: tuple[str, ...]
    schema: Mapping[str, Any]
    lines: Mapping[str, Any] | None = None
    children: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    search: tuple[str, ...] = ()
    readonly: tuple[str, ...] = ()


@dataclass(frozen=True)
class Route:
    rule: str
    method: str
    endpoint: str
    crud: Crud | None = None

    @property
    def key(self) -> str:
        return f"{self.method} {self.rule}"


# ------------------------------------------------------------------ who may call a route
@dataclass
class Access:
    """Who may call a route. Each text starts with "refused:" when that scheme cannot call it (the screen shows it so)."""

    session: str
    agent_key: str
    api_key: str
    security: list[dict[str, list[str]]]
    permissions: list[str] = field(default_factory=list)
    agent: bool = True  # an Agent Key is admitted (401 invalid_key / 429 rate_limited possible)
    refused_403: bool = True  # 403 forbidden is possible for a caller

    def table(self) -> dict[str, str]:
        return {"session": self.session, "agentKey": self.agent_key, "apiKey": self.api_key}


def _perm_text(perms: list[str]) -> str:
    if not perms:
        return "administrators only"
    if len(perms) == 1:
        return f"the permission `{perms[0]}` (the administrator role has every permission)"
    return "one of the permissions " + ", ".join(f"`{p}`" for p in perms) + " (the administrator role has all)"


def access_of(route: Route, enums: Mapping[str, tuple[str, ...]] | None = None) -> Access:
    """Who may call this route with this method: the rules of the guard (powererp/modules/auth) and of
    powererp/core/permissions.py, as text for each scheme and as OpenAPI security requirements."""
    ep, method, rule = route.endpoint, route.method, route.rule
    write = method in WRITES
    session_req: dict[str, list[str]] = {"Session": [], "Csrf": []} if write else {"Session": []}
    if rule.startswith("/cgi-bin/"):
        return Access(
            "refused: 401 `unauthorized` (a session does not open the PowerWARE services)",
            "allowed",
            "allowed: `ERP_API_KEY`, required when it is set (without it the services answer 401, unless "
            "`ERP_POWERWARE_OPEN=1`, for local development only)",
            [{"ApiKey": []}, {"AgentKey": []}],
            refused_403=False,
        )
    if rule in permissions.OPEN_PATHS:
        if ep in permissions.PERSON_ENDPOINTS:  # GET /api/auth/me: the session cookie only
            return Access(
                "the session cookie (401 `unauthorized` without one)",
                "refused: 401 `unauthorized` (a key has no person; the session cookie only)",
                "refused: 401 `unauthorized` (no person behind the API key)",
                [{"Session": []}],
                agent=False,
                refused_403=False,
            )
        what = "open: no authentication" if rule != "/api/auth/logout" else "open (ends the session of the cookie)"
        return Access(what, what, what, [{}], agent=False, refused_403=False)
    if ep in permissions.PERSON_ENDPOINTS:
        return Access(
            "any signed-in user (their own account)",
            "refused: 401 `unauthorized` (no person behind a key)",
            "refused: 401 `unauthorized` (no person behind the API key)",
            [session_req],
            refused_403=False,  # any signed-in user: never forbidden (a change without the CSRF header: 403 csrf)
        )
    if ep in permissions.SESSION_ADMIN_ENDPOINTS:
        return Access(
            "a signed-in administrator only (403 `forbidden` for other roles)",
            "refused: 403 `forbidden` (a signed-in administrator only)",
            "refused: 403 `forbidden`",
            [session_req],
        )
    if ep in permissions.ADMIN_ENDPOINTS:
        return Access(
            "the administrator role only (403 `forbidden` for other roles)",
            "allowed (a key acts as an administrator)",
            "refused: 403 `forbidden` (administrator routes)",
            [session_req, {"AgentKey": []}],
        )
    both: list[dict[str, list[str]]] = [session_req, {"AgentKey": []}, {"ApiKey": []}]
    if ep in permissions.OPEN_ENDPOINTS:
        return Access("any signed-in user", "allowed", "allowed", both, refused_403=write)
    if ep == permissions.LOOKUP_ENDPOINT:
        return Access(
            "the view permission of a screen that shows the list (`LOOKUP_SCREENS` in "
            "powererp/core/permissions.py); the administrator role reads every list",
            "allowed",
            "allowed",
            both,
        )
    perms = _route_permissions(route, enums or {})
    if perms is None:
        raise ValueError(f"{route.key}: the endpoint {ep} has no access rule in powererp/core/permissions.py")
    return Access(_perm_text(perms), "allowed", "allowed", both, permissions=perms)


def _route_permissions(route: Route, enums: Mapping[str, tuple[str, ...]]) -> list[str] | None:
    args = {name: "x" for _conv, name in ARG.findall(route.rule)}
    values = next(((n, v) for n, v in enums.items() if n in args), None)
    if values is None:
        return permissions.required(route.endpoint, route.method, args)
    name, choices = values
    found: list[str] = []
    for choice in choices:
        for p in permissions.required(route.endpoint, route.method, {**args, name: choice}) or []:
            label = f"{p} ({name} {choice})"
            found.append(label)
    return found


def access_markdown(a: Access) -> str:
    return ACCESS_MARK + f"\n\n- Session: {a.session}\n- Agent Key: {a.agent_key}\n- `X-API-Key`: {a.api_key}"


# ------------------------------------------------------------------ paths and parameters
def _crud_path(route: Route) -> tuple[str, list[tuple[str, str]]]:
    """The OpenAPI path of a rule, and its parameters [(name, converter)]: a <path:key> of a CRUD route is its key
    fields, one segment each (/api/locations/<path:key> -> /api/locations/{cWarehouse}/{cCode})."""
    params: list[tuple[str, str]] = []

    def sub(m: re.Match[str]) -> str:
        conv, name = m.group(1) or "string", m.group(2)
        if conv == "path" and route.crud is not None:
            params.extend((k, "string") for k in route.crud.keys)
            return "/".join("{" + k + "}" for k in route.crud.keys)
        params.append((name, conv))
        return "{" + name + "}"

    return ARG.sub(sub, route.rule), params


def openapi_path(route: Route) -> str:
    return _crud_path(route)[0]


def operation_id(route: Route) -> str:
    rule = route.rule.split("/SkyAI/", 1)[-1] if route.rule.startswith("/cgi-bin/") else route.rule
    words = [w for w in re.split(r"[^A-Za-z0-9]+", ARG.sub(lambda m: "by " + m.group(2), rule)) if w and w != "api"]
    return route.method.lower() + "".join(w[:1].upper() + w[1:] for w in words)


def _path_params(route: Route, op: Op) -> list[dict[str, Any]]:
    _path, params = _crud_path(route)
    out = []
    for name, conv in params:
        schema: dict[str, Any] = {"type": "integer"} if conv == "int" else {"type": "string"}
        if name in op.path_enums:
            schema["enum"] = list(op.path_enums[name])
        if route.crud is not None and name in route.crud.keys:
            kind = route.crud.schema.get(name, "s")
            schema = dict(KIND_SCHEMA.get(kind, {"type": "string"})) if isinstance(kind, str) else schema
            default = f"The key field `{name}` of the record."
        else:
            default = f"The `{name}` of the record." if name not in ("action", "kind") else f"The {name}."
        out.append(
            {
                "name": name,
                "in": "path",
                "required": True,
                "description": op.path_params.get(name, default),
                "schema": schema,
            }
        )
    return out


def _param(p: Any) -> dict[str, Any]:
    schema: dict[str, Any]
    if p.type == "date":
        schema = {"type": "string", "format": "date"}
    elif p.type in ("integer", "number", "boolean"):
        schema = {"type": p.type}
    else:
        schema = {"type": "string"}
    if p.enum:
        schema["enum"] = list(p.enum)
    out: dict[str, Any] = {"name": p.name, "in": p.where, "description": p.description, "schema": schema}
    if p.required:
        out["required"] = True
    if p.example is not None:
        out["example"] = p.example
    return out


# ------------------------------------------------------------------ bodies
def _kind_schema(kind: Any) -> dict[str, Any]:
    if isinstance(kind, tuple):
        return {"type": "string", "enum": list(kind)}
    return dict(KIND_SCHEMA.get(kind, {"type": "string"}))


def _record_schema(crud: Crud, skip: Iterable[str] = ()) -> dict[str, Any]:
    skipped = set(skip)
    props = {f: _kind_schema(k) for f, k in crud.schema.items() if f not in skipped}
    lists = {}
    if crud.lines:
        lists["lines"] = crud.lines
    lists.update(crud.children)
    for key, schema in lists.items():
        props[key] = {
            "type": "array",
            "description": "A child list: sent, it replaces the whole list.",
            "items": {"type": "object", "properties": {f: _kind_schema(k) for f, k in schema.items()}},
        }
    return {"type": "object", "properties": props}


def schema_name(route: Route) -> str:
    """The name of the record schema of a CRUD route: /api/tax-codes/<path:key> -> TaxCode."""
    segment = route.rule.split("/")[2]
    for plural, one in (("ices", "ix"), ("ies", "y"), ("s", "")):
        if segment.endswith(plural) and not segment.endswith("ss"):
            segment = segment[: -len(plural)] + one
            break
    return "".join(w[:1].upper() + w[1:] for w in segment.split("-"))


def _record_ref(route: Route, shared: dict[str, Any]) -> dict[str, Any]:
    """A $ref to the record schema of the route's service, added once to components.schemas."""
    assert route.crud is not None
    name = schema_name(route)
    shared.setdefault(name, _record_schema(route.crud))
    return {"$ref": f"#/components/schemas/{name}"}


def _example_schema(example: Any) -> dict[str, Any]:
    if isinstance(example, list):
        return {"type": "array", "items": _example_schema(example[0]) if example else {}}
    if isinstance(example, dict):
        return {"type": "object"}
    if isinstance(example, bool):
        return {"type": "boolean"}
    if isinstance(example, int | float):
        return {"type": "number"}
    return {"type": "string"}


def _filter_example(example: Any, crud: Crud, skip: Iterable[str] = ()) -> Any:
    """A record as GET answers it, cut to the fields a create / update takes."""
    if not isinstance(example, dict):
        return example
    skipped = set(skip) | set(crud.readonly)
    out = {k: v for k, v in example.items() if k in crud.schema and k not in skipped}
    lists: dict[str, Mapping[str, Any]] = dict(crud.children)
    if crud.lines:
        lists["lines"] = crud.lines
    for key, schema in lists.items():
        if isinstance(example.get(key), list):
            out[key] = [
                {k: v for k, v in ln.items() if k in schema} if isinstance(ln, dict) else ln for ln in example[key]
            ]
    return out


# ------------------------------------------------------------------ responses
def _error_value(code: str, fld: str = "") -> dict[str, str]:
    out = {"error": code}
    if fld:
        out["field"] = fld
    if code in EXAMPLE_DETAIL:  # the answer carries a detail (password_short: the minimum length)
        out["detail"] = EXAMPLE_DETAIL[code]
    return out


def parse_error(spec: str) -> tuple[int, str, str]:
    """ "409 duplicate/cCode" -> (409, "duplicate", "cCode"); "required" -> (422, "required", "")."""
    head, _, rest = spec.partition(" ")
    if not rest:
        head, rest = "", head
    code, _, fld = rest.partition("/")
    return (int(head) if head else status_of(code)), code, fld


# The reason phrases that changed between Python versions (3.13 renamed 422 after RFC 9110): fixed here so the
# generated docs are the same whatever interpreter exports them.
_PHRASES = {413: "Content Too Large", 414: "URI Too Long", 416: "Range Not Satisfiable", 422: "Unprocessable Content"}


def _error_response(status: int, items: list[tuple[str, str]], description: str = "") -> dict[str, Any]:
    examples = {}
    for code, fld in items:
        name = code + (f"/{fld}" if fld else "")
        examples[name] = {
            "summary": ERRORS.get(code, (status, code))[1].split(". ")[0].rstrip("."),
            "value": _error_value(code, fld),
        }
    desc = description or _PHRASES.get(status, HTTPStatus(status).phrase) + "."
    return {
        "description": desc,
        "content": {JSON: {"schema": {"$ref": "#/components/schemas/Error"}, "examples": examples}},
    }


def _success(op: Op, route: Route, shared: dict[str, Any]) -> dict[str, Any]:
    media = op.media
    desc = op.response_description or ("Created." if op.status == 201 else "OK.")
    if media.startswith(BINARY) or media in ("text/html",):
        schema: dict[str, Any] = (
            {"type": "string", "contentMediaType": media}
            if media == "text/html"
            else {"type": "string", "format": "binary"}
        )
        content: dict[str, Any] = {"schema": schema}
        if op.response is not None:
            content["example"] = op.response
        return {"description": desc, "content": {media: content}}
    if op.response_schema is not None:
        schema = op.response_schema
    elif op.paged:
        schema = {"$ref": "#/components/schemas/Page"}
    elif op.crud in ("read", "create", "update") and route.crud is not None:
        schema = _record_ref(route, shared)
    else:
        schema = _example_schema(op.response) if op.response is not None else {"type": "object"}
    content = {"schema": schema}
    if op.more_examples:  # several answers with the success status (PowerWARE: ttInvoice or ttError)
        examples = {"success": {"summary": desc, "value": op.response}} if op.response is not None else {}
        examples.update({name: {"summary": name, "value": v} for name, v in op.more_examples.items()})
        content["examples"] = examples
    elif op.response is not None:
        content["example"] = op.response
    return {"description": desc, "content": {media: content}}


TT_ERROR = '<?xml version="1.0"?>\n<dsOutput><ttError><cErreur>server_error</cErreur></ttError></dsOutput>'
XML_ERROR = {"type": "string", "description": "XML `dsOutput` / `ttError` (PowerWARE format)."}
_SERVER_ERROR_XML: dict[str, Any] = {
    "description": "Unexpected error, PowerWARE format.",
    "content": {XML: {"schema": XML_ERROR, "example": TT_ERROR}},
}

# the answers most operations share, in components.responses: (status, codes) -> name
SHARED_ERRORS = {
    (401, ("unauthorized",)): "Unauthorized",
    (401, ("unauthorized", "invalid_key")): "UnauthorizedOrInvalidKey",
    (403, ("forbidden",)): "Forbidden",
    (403, ("forbidden", "csrf")): "ForbiddenOrCsrf",
    (403, ("csrf",)): "Csrf",
    (429, ("rate_limited", "too_many_attempts")): "RateLimitedOrTooManyAttempts",
    (429, ("rate_limited",)): "RateLimited",
    (429, ("too_many_attempts",)): "TooManyAttempts",
}
# Retry-After: only the Agent Key over ERP_AGENT_RATE_LIMIT (powererp/modules/auth: rate_limited); the throttle of an
# address (too_many_attempts: sign-ins, wrong keys) answers a plain 429
RETRY_AFTER = {
    "headers": {
        "Retry-After": {
            "$ref": "#/components/headers/RetryAfter",
        }
    }
}


def _responses(
    op: Op, route: Route, access: Access, has_body: bool, json_body: bool, shared: dict[str, Any]
) -> dict[str, Any]:
    out: dict[str, Any] = {str(op.status): _success(op, route, shared)}
    pw = route.rule.startswith("/cgi-bin/")
    for r in op.responses:
        content: dict[str, Any] = {"schema": r.schema or _example_schema(r.example)}
        if r.example is not None:
            content["example"] = r.example
        out[str(r.status)] = {"description": r.description, "content": {r.media: content}}
    by_status: dict[int, list[tuple[str, str]]] = {}

    def add(status: int, code: str, fld: str = "") -> None:
        items = by_status.setdefault(status, [])
        if (code, fld) not in items:
            items.append((code, fld))

    _path, params = _crud_path(route)
    if json_body and not pw:
        add(400, "invalid_body")
    for spec in op.errors:
        add(*parse_error(spec))
    if params and not pw and not any(s == 404 for s in by_status):
        add(404, "not_found")
    if access.security != [{}]:
        add(401, "unauthorized")
        if access.agent:
            add(401, "invalid_key")
    if access.refused_403 and not pw:
        add(403, "forbidden")
    if route.method in WRITES and any("Csrf" in s for s in access.security):
        add(403, "csrf")
    if access.agent and access.security != [{}]:
        add(429, "rate_limited")
        add(429, "too_many_attempts")
    if 500 in by_status:  # the operation's own 500 codes (backup: pg_dump_missing...): and any other failure
        add(500, "server_error")
    for status in sorted(by_status):
        if str(status) in out:
            continue  # an answer of its own (PowerWARE) wins
        codes = tuple(code for code, fld in by_status[status] if not fld)
        if len(codes) == len(by_status[status]) and (status, codes) in SHARED_ERRORS:
            out[str(status)] = {"$ref": "#/components/responses/" + SHARED_ERRORS[(status, codes)]}
            continue
        resp = _error_response(status, by_status[status])
        if status == 429 and ("rate_limited", "") in by_status[status]:
            resp |= RETRY_AFTER
        out[str(status)] = resp
    if has_body:
        out["413"] = {"$ref": "#/components/responses/TooLarge" + ("Xml" if pw else "")}
    server = {"$ref": "#/components/responses/ServerError" + ("Xml" if pw else "")}
    if "500" not in out:
        out["500"] = server
    elif pw:  # the service's own JSON 500 (inside its try): an error outside it still answers the XML ttError
        own = out["500"]
        own[
            "description"
        ] += " Answered as JSON by the service itself; an error raised outside it (rare) answers the XML `ttError`."
        own["content"] = {**own["content"], XML: _SERVER_ERROR_XML["content"][XML]}
    return dict(sorted(out.items()))


# ------------------------------------------------------------------ the document
def _operation(route: Route, op: Op, shared: dict[str, Any]) -> dict[str, Any]:
    access = access_of(route, op.path_enums)
    params = _path_params(route, op)
    if op.paged == "list":
        search = route.crud.search if route.crud is not None else op.search
        if search:
            fields = ", ".join(f"`{f}`" for f in search)
            q = {
                "name": "q",
                "in": "query",
                "description": f"Search: the items containing this text (ignoring case) in {fields}.",
                "schema": {"type": "string"},
            }
            params.append(q)
        else:
            params.append({"$ref": "#/components/parameters/q"})
        params += [{"$ref": f"#/components/parameters/{n}"} for n in ("filters", "sort", "dir", "page", "size")]
    elif op.paged == "asked":
        params += [{"$ref": f"#/components/parameters/{n}"} for n in ("page", "size")]
    params += [_param(p) for p in op.params]
    body: dict[str, Any] | None = None
    json_body = False
    if op.body is not None or op.request is not None or op.crud in ("create", "update"):
        schema: dict[str, Any]
        example = op.request
        if op.body is not None:
            schema = op.body
        elif op.crud in ("create", "update") and route.crud is not None:
            skip = route.crud.keys if op.crud == "update" else ()
            schema = _record_ref(route, shared)
            if skip:
                schema = {**schema, "description": "The record; its key fields come from the path and cannot change."}
            example = _filter_example(op.request, route.crud, skip)
        else:
            schema = _example_schema(op.request) if op.body_media == JSON else {"type": "string"}
        content: dict[str, Any] = {"schema": schema}
        if example is not None:
            content["example"] = example
        body = {"required": True, "content": {op.body_media: content}}
        json_body = op.body_media == JSON
    description = op.description.strip()
    if op.notes:
        description += "\n\n" + "\n".join(f"- {n}" for n in op.notes)
    description += access_markdown(access)
    out: dict[str, Any] = {
        "tags": [op.tag],
        "summary": op.summary,
        "description": description,
        "operationId": operation_id(route),
    }
    if params:
        out["parameters"] = params
    if body is not None:
        out["requestBody"] = body
    out["responses"] = _responses(op, route, access, body is not None, json_body, shared)
    out["security"] = access.security
    out["x-powererp-access"] = access.table()
    if access.permissions:
        out["x-powererp-permissions"] = access.permissions
    out["x-powererp-endpoint"] = route.endpoint
    return out


def _components(records: Mapping[str, Any]) -> dict[str, Any]:
    error = {
        "type": "object",
        "required": ["error"],
        "properties": {
            "error": {"type": "string", "description": "The error code (see *Errors*).", "enum": list(ERRORS)},
            "field": {"type": "string", "description": "The field or query parameter the error is about."},
            "detail": {"type": "string", "description": "More information, for some codes."},
        },
        "example": {"error": "duplicate", "field": "cCode"},
    }
    tt_error, xml_error = TT_ERROR, XML_ERROR
    return {
        "securitySchemes": {
            "AgentKey": {
                "type": "http",
                "scheme": "bearer",
                "bearerFormat": "perp_ak_<43 characters>",
                "description": "An Agent Key of *Administration > API keys*, sent as `Authorization: Bearer perp_ak_...`. "
                "Acts as the administrator `agent:<name>`; every call is logged. Decision 0034.",
            },
            "ApiKey": {
                "type": "apiKey",
                "in": "header",
                "name": "X-API-Key",
                "description": "`ERP_API_KEY` of the server (the key of SkyAI and scripts). Not an administrator: the "
                "administrator routes answer 403. Decisions 0005, 0014.",
            },
            "Session": {
                "type": "apiKey",
                "in": "cookie",
                "name": "powererp_session",
                "description": "The cookie of `POST /api/auth/login` (12 hours). The rights of the user's role.",
            },
            "Csrf": {
                "type": "apiKey",
                "in": "header",
                "name": "X-Requested-With",
                "description": "`PowerERP`: required with the session cookie on POST, PUT, PATCH and DELETE (else 403 "
                "`csrf`), unless the request's `Origin` (or `Referer`) is the same scheme and host as PowerERP (a "
                "browser form of the same site). Not needed with a key.",
            },
        },
        "schemas": {
            "Error": error,
            "Page": {
                "type": "object",
                "required": ["total", "page", "size", "items"],
                "properties": {
                    "total": {"type": "integer", "description": "Items matching the search and filters."},
                    "page": {"type": "integer", "description": "This page, from 1."},
                    "size": {"type": "integer", "description": "Items per page."},
                    "items": {"type": "array", "items": {"type": "object"}},
                },
            },
            "Ok": {"type": "object", "properties": {"ok": {"type": "boolean", "const": True}}},
            **{name: records[name] for name in sorted(records)},
        },
        "parameters": {
            "page": {
                "name": "page",
                "in": "query",
                "description": "Page number, from 1.",
                "schema": {"type": "integer", "minimum": 1, "default": 1},
            },
            "size": {
                "name": "size",
                "in": "query",
                "description": "Items per page.",
                "schema": {"type": "integer", "minimum": 1, "maximum": 500, "default": 25},
            },
            "q": {
                "name": "q",
                "in": "query",
                "description": "Search: the items containing this text (ignoring case) in the searched fields.",
                "schema": {"type": "string"},
            },
            "sort": {
                "name": "sort",
                "in": "query",
                "description": "The field to sort on.",
                "schema": {"type": "string"},
            },
            "dir": {
                "name": "dir",
                "in": "query",
                "description": "Sort direction.",
                "schema": {"type": "string", "enum": ["asc", "desc"], "default": "asc"},
            },
            "filters": {
                "name": "filters",
                "in": "query",
                "description": "Filters `f_<field>=value`: the items whose field equals the value (ignoring case), e.g. `f_cStatus=draft`.",
                "style": "form",
                "explode": True,
                "schema": {
                    "type": "object",
                    "propertyNames": {"pattern": "^f_"},
                    "additionalProperties": {"type": "string"},
                },
            },
        },
        "headers": {
            "RetryAfter": {
                "description": "Seconds to wait before the next call (1 to 60). Sent with `rate_limited` only (an "
                "Agent Key over `ERP_AGENT_RATE_LIMIT` calls a minute); `too_many_attempts` (too many failed "
                "sign-ins or wrong keys from one address) has no `Retry-After`: wait `ERP_LOGIN_IP_MINUTES` minutes.",
                "schema": {"type": "integer"},
            }
        },
        "responses": {
            **{
                name: (
                    _error_response(status, [(c, "") for c in codes]) | (RETRY_AFTER if "rate_limited" in codes else {})
                )
                for (status, codes), name in SHARED_ERRORS.items()
            },
            "ServerError": _error_response(
                500, [("server_error", "")], "Unexpected error (the cause is in the server log)."
            ),
            "TooLarge": _error_response(413, [("too_large", "")], "The body is larger than `ERP_MAX_CONTENT_LENGTH`."),
            "ServerErrorXml": _SERVER_ERROR_XML,
            "TooLargeXml": {
                "description": "The body is larger than `ERP_MAX_CONTENT_LENGTH`, PowerWARE format.",
                "content": {XML: {"schema": xml_error, "example": tt_error.replace("server_error", "too_large")}},
            },
        },
    }


def build_openapi(routes: Iterable[Route], areas: Iterable[Area]) -> dict[str, Any]:
    """The OpenAPI document. Raises ValueError when a route has no Op or an Op names no route (the drift check)."""
    areas = list(areas)
    ops = {op.key: op for a in areas for op in a.ops}
    routes = list(routes)
    by_key = {r.key: r for r in routes}
    missing = sorted(set(by_key) - set(ops))
    unknown = sorted(set(ops) - set(by_key))
    if missing or unknown:
        raise ValueError(f"API documentation out of date: undocumented {missing}, unknown {unknown}")
    paths: dict[str, dict[str, Any]] = {}
    records: dict[str, Any] = {}
    for a in areas:
        for op in a.ops:
            route = by_key[op.key]
            paths.setdefault(openapi_path(route), {})[route.method.lower()] = _operation(route, op, records)
    tags = [{"name": a.tag, "description": a.description} for a in areas]
    groups: dict[str, list[str]] = {}
    for a in areas:
        groups.setdefault(a.group, []).append(a.tag)
    return {
        "openapi": OPENAPI_VERSION,
        "info": {
            "title": TITLE,
            "version": API_VERSION,
            "description": guide_markdown(catalogue()),
        },
        "servers": [
            {
                "url": "{base_url}",
                "description": "The PowerERP server",
                "variables": {"base_url": {"default": "http://localhost:5050"}},
            }
        ],
        "tags": tags,
        "x-tagGroups": [{"name": n, "tags": t} for n, t in groups.items()],
        "x-errorCatalogue": catalogue(),
        "paths": paths,
        "components": _components(records),
        "security": [{"AgentKey": []}, {"ApiKey": []}, {"Session": []}],
    }


def counts(spec: Mapping[str, Any]) -> dict[str, int]:
    """Operations per tag group (for the report and the screen)."""
    tag_group = {t: g["name"] for g in spec.get("x-tagGroups", []) for t in g["tags"]}
    out: dict[str, int] = {}
    for item in spec["paths"].values():
        for op in item.values():
            g = tag_group.get(op["tags"][0], "")
            out[g] = out.get(g, 0) + 1
    return out
