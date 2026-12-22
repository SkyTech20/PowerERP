"""The hand-written part of the API documentation: one Op per route and method, grouped in areas (powererp/apidocs/areas).

The generated part comes from the code (powererp/apidocs/builder.py): the paths, methods and path parameters (the Flask
url_map), who may call each route (powererp/core/permissions.py and the guard of powererp/modules/auth), and the request
fields of the CRUD routes (the field schema of their CrudService). An Op adds what the code cannot say: a summary, a
description, the query parameters, the request and response examples and the errors of the route.

An Op is keyed by "<METHOD> <Flask rule>", e.g. "GET /api/tax-groups/<code>/calc". tests/test_apidocs.py fails when a
route has no Op or an Op names a route that does not exist.

Errors are written "<status> <code>[/<field>]", e.g. "409 duplicate/cCode": the code is one of the catalogue
(powererp/apidocs/errors.py); the field is the "field" of the answer.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

JSON = "application/json"
XML = "application/xml"


@dataclass(frozen=True)
class P:
    """A query (or header) parameter. `type`: string, integer, number, boolean, date (YYYY-MM-DD)."""

    name: str
    description: str
    type: str = "string"
    required: bool = False
    enum: tuple[str, ...] = ()
    example: Any = None
    where: str = "query"


# The header of the POST actions that take an Idempotency-Key (powererp/core/idempotency.py, decision 0042)
IDEMPOTENCY_KEY = P(
    "Idempotency-Key",
    "A key of yours (1 to 255 printable characters, e.g. a UUID), new for each new request: a retry with the same key "
    "and the same request answers the first answer again. Kept 48 hours.",
    where="header",
    example="5f0c7a52-2b1e-4c4b-9d6f-0e8a4f1d2c3b",
)
IDEMPOTENCY_ERRORS = (
    "422 invalid_value/Idempotency-Key",
    "409 idempotency_in_progress/Idempotency-Key",
    "422 idempotency_mismatch/Idempotency-Key",
)

# The stale check of a versioned document (powererp/core/versioning.py, decision 0041 §11.2)
IF_MATCH = P(
    "If-Match",
    'The version the change was made from: the `ETag` of the read (`"3"`), or `iVersion` in the body. Another '
    "version is stored: 409 `stale_version` (read it again). Not sent: not checked.",
    where="header",
    example='"3"',
)
VERSION_ERRORS = ("422 invalid_value/If-Match", "422 invalid_value/iVersion", "409 stale_version/iVersion")


@dataclass(frozen=True)
class Resp:
    """A response of its own (a status other than the default ones, another media type)."""

    status: int
    description: str
    example: Any = None
    media: str = JSON
    schema: dict[str, Any] | None = None


@dataclass
class Op:
    key: str  # "<METHOD> <Flask rule>"
    summary: str
    description: str = ""
    params: tuple[P, ...] = ()  # query / header parameters (the path parameters come from the rule)
    path_params: dict[str, str] = field(default_factory=dict)  # name -> description (default: generated)
    path_enums: dict[str, tuple[str, ...]] = field(default_factory=dict)  # name -> values (e.g. an action)
    paged: str = ""  # "list": search, f_ filters, sort and pages (core.pagination); "asked": pages when asked
    search: tuple[str, ...] = ()  # the fields q searches (a list that is not a CRUD route)
    body: dict[str, Any] | None = None  # JSON schema of the request body (None: no body)
    body_media: str = JSON
    request: Any = None  # request body example
    response: Any = None  # success example
    more_examples: dict[str, Any] = field(default_factory=dict)  # other answers with the success status (name -> value)
    status: int = 200  # success status
    media: str = JSON  # success media type
    response_schema: dict[str, Any] | None = None
    response_description: str = ""
    errors: tuple[str, ...] = ()  # "<status> <code>[/<field>]"
    responses: tuple[Resp, ...] = ()  # other answers (PowerWARE: XML ttError, French messages)
    notes: tuple[str, ...] = ()  # access notes shown with the authentication of the operation
    crud: str = ""  # filled by crud(): "list", "create", "read", "update", "delete"
    crud_item: str = ""  # filled by crud(): the item rule, whose GET example gives the examples of the five
    tag: str = ""  # filled from the area

    @property
    def method(self) -> str:
        return self.key.split(" ", 1)[0]

    @property
    def rule(self) -> str:
        return self.key.split(" ", 1)[1]


EXAMPLES_DIR = Path(__file__).resolve().parent / "examples"


def load_examples(name: str) -> dict[str, dict[str, Any]]:
    """The examples of an area: powererp/apidocs/examples/<name>.json, {key: {"request", "response", "status"}}.
    Captured from the demo data on a scratch server, then kept by hand (decision 0036)."""
    data: dict[str, dict[str, Any]] = json.loads((EXAMPLES_DIR / f"{name}.json").read_text(encoding="utf-8"))
    return data


@dataclass
class Area:
    """A tag of the documentation (a folder of the Postman collection): its operations, in display order."""

    tag: str
    description: str
    ops: list[Op]
    group: str = "PowerERP API"
    examples: dict[str, dict[str, Any]] = field(default_factory=dict)  # key -> {"request", "response", "status"}

    def __post_init__(self) -> None:
        for op in self.ops:
            op.tag = self.tag
            ex = self.examples.get(op.key)
            if ex and int(ex.get("status") or op.status) < 400:
                if op.request is None and "request" in ex:
                    op.request = ex["request"]
                if op.response is None and "response" in ex:
                    op.response = ex["response"]
        for op in self.ops:  # the five operations of a master file: from the record GET answers
            row = self.examples.get(f"GET {op.crud_item}", {}).get("response") if op.crud_item else None
            if not isinstance(row, dict):
                continue
            short = {k: v for k, v in row.items() if not isinstance(v, list)}
            if op.crud == "list" and op.response is None:
                op.response = {"total": 1, "page": 1, "size": 25, "items": [short]}
            elif op.crud in ("create", "update"):
                op.request = op.request if op.request is not None else row
                op.response = op.response if op.response is not None else row
            elif op.crud == "delete" and op.response is None:
                op.response = {"ok": True}


def crud(
    collection: str,
    item: str,
    one: str,
    many: str,
    *,
    description: str = "",
    create_errors: tuple[str, ...] = (),
    update_errors: tuple[str, ...] = (),
    delete_errors: tuple[str, ...] = ("409 in_use",),
    key_help: str = "",
    body: dict[str, Any] | None = None,
) -> list[Op]:
    """The five operations of a master file (powererp.modules.common.crud.register_crud_routes, or a route written in
    the same shape): list, create, read, update, delete. `one` / `many`: "a tax code" / "tax codes". The fields of the
    request body come from the service's field schema (builder), or `body` for a route written by hand; the examples
    from the record of the area's examples for "GET <item>"."""
    base = description.strip()
    path_help = {"key": key_help} if key_help else {}
    ops = [
        Op(
            f"GET {collection}",
            f"List {many}",
            (base + "\n\n" if base else "") + f"The {many}, searched, filtered, sorted and paged (see *Lists*). "
            "The child lists of a record (its lines...) are left out: read one record for them.",
            paged="list",
            crud="list",
        ),
        Op(
            f"POST {collection}",
            f"Create {one}",
            f"Creates {one}. The fields not sent take their default value. Answers the record as saved.",
            status=201,
            body=body,
            errors=("422 required", "409 duplicate", *create_errors),
            crud="create",
        ),
        Op(
            f"GET {item}",
            f"Read {one}",
            "One record, with its child lists. 404 `not_found` when there is none with this key.",
            path_params=dict(path_help),
            crud="read",
        ),
        Op(
            f"PUT {item}",
            f"Update {one}",
            "Changes the fields sent (the key fields of the record cannot change; a child list sent replaces the "
            "whole list). Answers the record as saved.",
            path_params=dict(path_help),
            body=body,
            errors=update_errors or create_errors,
            crud="update",
        ),
        Op(
            f"DELETE {item}",
            f"Delete {one}",
            "Deletes the record. Refused while other records use it.",
            path_params=dict(path_help),
            errors=delete_errors,
            crud="delete",
        ),
    ]
    for op in ops:
        op.crud_item = item
    return ops


def obj(props: dict[str, Any], required: tuple[str, ...] = ()) -> dict[str, Any]:
    """A JSON schema object: {"name": "string"} or {"name": {...schema}}; short type names are expanded."""
    out: dict[str, Any] = {"type": "object", "properties": {k: _schema(v) for k, v in props.items()}}
    if required:
        out["required"] = list(required)
    return out


def _schema(v: Any) -> dict[str, Any]:
    if isinstance(v, dict):
        return v
    if isinstance(v, tuple):
        return {"type": "string", "enum": list(v)}
    if isinstance(v, str) and " " in v:  # "string Some description"
        kind, desc = v.split(" ", 1)
        return {**_schema(kind), "description": desc}
    simple: dict[str, dict[str, Any]] = {
        "string": {"type": "string"},
        "integer": {"type": "integer"},
        "number": {"type": "number"},
        "decimal": {"type": ["string", "number"], "description": 'a decimal number, answered as text ("12.50")'},
        "boolean": {"type": "boolean"},
        "date": {"type": "string", "format": "date"},
        "datetime": {"type": "string", "format": "date-time"},
        "array": {"type": "array", "items": {"type": "object"}},
        "object": {"type": "object"},
    }
    return simple.get(str(v), {"type": "string"})
