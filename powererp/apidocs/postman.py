"""The Postman collection (v2.1) and environment of the API, built from the OpenAPI document (decision 0036).

A folder per tag (module), the PowerWARE-compatible services in a folder of their own; one request per operation with
its example answers. The collection authenticates with `Bearer {{agent_key}}`; the PowerWARE folder with
`X-API-Key: {{api_key}}` (an Agent Key works there too); the routes a key cannot call (sign-in, the person's own
account, the management of the keys) use the session cookie Postman keeps after "Sign in".
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Mapping
from typing import Any

from .builder import PW_GROUP

SCHEMA = "https://schema.getpostman.com/json/collection/v2.1.0/collection.json"
NAMESPACE = uuid.UUID("6f1d2a52-7c1e-4a4e-9a0f-2c5d0e1b7a10")
NAME = "PowerERP API"
BEARER = {"type": "bearer", "bearer": [{"key": "token", "value": "{{agent_key}}", "type": "string"}]}
API_KEY = {
    "type": "apikey",
    "apikey": [
        {"key": "key", "value": "X-API-Key", "type": "string"},
        {"key": "value", "value": "{{api_key}}", "type": "string"},
        {"key": "in", "value": "header", "type": "string"},
    ],
}
NO_AUTH = {"type": "noauth"}


def _id(*parts: str) -> str:
    return str(uuid.uuid5(NAMESPACE, "/".join(parts)))


def _sample(schema: Mapping[str, Any], name: str) -> str:
    if "example" in schema:
        return str(schema["example"])
    if schema.get("enum"):
        return str(schema["enum"][0])
    return {"integer": "1", "boolean": "true"}.get(str(schema.get("type")), "")


def _body_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return json.dumps(value, indent=2, ensure_ascii=False)


def _url(path: str, op: Mapping[str, Any], spec: Mapping[str, Any]) -> dict[str, Any]:
    """{{base_url}}/api/x/:code?... with the path variables and the query parameters (optional ones disabled)."""
    segments = [re.sub(r"^\{(\w+)\}$", r":\1", s) for s in path.strip("/").split("/")]
    variables, query = [], []
    for p in op.get("parameters", []):
        if "$ref" in p:
            p = spec["components"]["parameters"][p["$ref"].rsplit("/", 1)[-1]]
        schema = p.get("schema", {})
        if p["in"] == "path":
            variables.append(
                {"key": p["name"], "value": _sample(schema, p["name"]), "description": p.get("description", "")}
            )
        elif p["in"] == "query":
            if p["name"] == "filters":
                query.append(
                    {"key": "f_<field>", "value": "", "description": p.get("description", ""), "disabled": True}
                )
                continue
            query.append(
                {
                    "key": p["name"],
                    "value": str(p["example"]) if "example" in p else _sample(schema, p["name"]),
                    "description": p.get("description", ""),
                    "disabled": not p.get("required", False),
                }
            )
    raw = "{{base_url}}/" + "/".join(segments)
    shown = [q for q in query if not q.get("disabled")]
    if shown:
        raw += "?" + "&".join(f"{q['key']}={q['value']}" for q in shown)
    url: dict[str, Any] = {"raw": raw, "host": ["{{base_url}}"], "path": segments}
    if query:
        url["query"] = query
    if variables:
        url["variable"] = variables
    return url


def _auth_of(op: Mapping[str, Any], powerware: bool) -> dict[str, Any] | None:
    """None: the folder's auth. The routes a key cannot call use the session cookie (noauth + CSRF header)."""
    schemes = {k for req in op.get("security", []) for k in req}
    if powerware:
        return None
    if "AgentKey" in schemes:
        return None
    return NO_AUTH


def _request(path: str, method: str, op: Mapping[str, Any], spec: Mapping[str, Any], powerware: bool) -> dict[str, Any]:
    headers: list[dict[str, Any]] = []
    body = op.get("requestBody", {}).get("content", {})
    req: dict[str, Any] = {"method": method.upper(), "header": headers, "url": _url(path, op, spec)}
    auth = _auth_of(op, powerware)
    if auth is not None:
        req["auth"] = auth
        if method.upper() in ("POST", "PUT", "PATCH", "DELETE") and op.get("security") != [{}]:
            headers.append({"key": "X-Requested-With", "value": "PowerERP", "description": "CSRF header of a session"})
    if body:
        media, content = next(iter(body.items()))
        headers.append({"key": "Content-Type", "value": media})
        lang = "json" if "json" in media else "xml" if "xml" in media else "text"
        req["body"] = {"mode": "raw", "raw": _body_text(content.get("example")), "options": {"raw": {"language": lang}}}
    req["description"] = op.get("description", "")
    return req


def _responses(op: Mapping[str, Any]) -> list[dict[str, Any]]:
    out = []
    for status, resp in op.get("responses", {}).items():
        if "$ref" in resp:
            continue  # the answers every operation shares (401, 403, 429, 413, 500): described once, not saved each time
        for media, content in resp.get("content", {}).items():
            bodies: list[tuple[str, Any]] = []
            if "example" in content:
                bodies.append((resp.get("description", ""), content["example"]))
            for ex_name, ex in content.get("examples", {}).items():
                bodies.append((ex_name, ex.get("value")))
            for label, value in bodies:
                if value is None or (
                    media.startswith(("application/octet", "image/", "application/vnd")) and int(status) < 300
                ):
                    continue
                lang = "json" if "json" in media else "xml" if "xml" in media else "html" if "html" in media else "text"
                out.append(
                    {
                        "name": f"{status} {label}".strip()[:120],
                        "status": _reason(int(status)),
                        "code": int(status),
                        "_postman_previewlanguage": lang,
                        "header": [{"key": "Content-Type", "value": media}],
                        "body": _body_text(value),
                    }
                )
    return out


REASONS = {
    200: "OK",
    201: "Created",
    400: "Bad Request",
    401: "Unauthorized",
    403: "Forbidden",
    404: "Not Found",
    405: "Method Not Allowed",
    409: "Conflict",
    413: "Payload Too Large",
    422: "Unprocessable Entity",
    423: "Locked",
    429: "Too Many Requests",
    500: "Internal Server Error",
}


def _reason(status: int) -> str:
    return REASONS.get(status, "")


def build_collection(spec: Mapping[str, Any]) -> dict[str, Any]:
    """The Postman collection v2.1 of the OpenAPI document."""
    tag_group = {t: g["name"] for g in spec.get("x-tagGroups", []) for t in g["tags"]}
    folders: dict[str, dict[str, Any]] = {}
    for tag in spec.get("tags", []):
        powerware = tag_group.get(tag["name"]) == PW_GROUP
        folder: dict[str, Any] = {"name": tag["name"], "description": tag.get("description", ""), "item": []}
        if powerware:
            folder["name"] = PW_GROUP
            folder["description"] = (
                tag.get("description", "")
                + "\n\nAuthentication of this folder: `X-API-Key: {{api_key}}` (`ERP_API_KEY`). An Agent Key is "
                "accepted too (decision 0034): set the folder's auth to Bearer `{{agent_key}}` to use it."
            )
            folder["auth"] = API_KEY
        folders[tag["name"]] = folder
    for path, item in spec["paths"].items():
        for method, op in item.items():
            tag = op["tags"][0]
            powerware = tag_group.get(tag) == PW_GROUP
            request = _request(path, method, op, spec, powerware)
            name = op["summary"]
            folders[tag]["item"].append(
                {
                    "id": _id(method, path),
                    "name": name,
                    "request": request,
                    "response": _responses(op),
                }
            )
    return {
        "info": {
            "_postman_id": _id("collection"),
            "name": NAME,
            "description": spec["info"]["description"],
            "schema": SCHEMA,
        },
        "auth": BEARER,
        "variable": [
            {"key": "base_url", "value": "http://localhost:5050", "type": "string"},
        ],
        "item": [f for f in folders.values() if f["item"]],
    }


def build_environment() -> dict[str, Any]:
    """The environment template: base_url, agent_key and api_key (the keys left empty)."""
    return {
        "id": _id("environment"),
        "name": "PowerERP",
        "values": [
            {"key": "base_url", "value": "http://localhost:5050", "type": "default", "enabled": True},
            {"key": "agent_key", "value": "", "type": "secret", "enabled": True},
            {"key": "api_key", "value": "", "type": "secret", "enabled": True},
        ],
        "_postman_variable_scope": "environment",
    }
