"""The versioned API path /api/v1 (decision 0041 §11.1): one mechanism for the whole server.

- A route written under `/api/v1/...` (the Sales v2 routes and every new one) answers there, and only there.
- Every other request to `/api/v1/<rest>` is the existing route `/api/<rest>`, the same handler: before Flask sees
  the request, its path is rewritten to `/api/<rest>` (the WSGI PATH_INFO). So the guard, the permissions, the
  plans, the audit log, the idempotency keys and the error handler see the very path they already know; no rule is
  duplicated and no check can be skipped by calling the alias (e.g. `/api/v1/platform/...` is guarded exactly as
  `/api/platform/...`). `/api/...` keeps working for the screens and the integrations until they move.
- `request.environ["powererp.api_v1"]` is True for a request that came through the alias (api_v1()).
- `/cgi-bin/` (the PowerWARE services) has no alias: their paths are the SkyAI contract.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from flask import Flask, request
from werkzeug.exceptions import MethodNotAllowed, NotFound
from werkzeug.routing import RequestRedirect

PREFIX = "/api/v1"
ENVIRON_KEY = "powererp.api_v1"


def _native(app: Flask, path: str, method: str) -> bool:
    """A route of the app is written under /api/v1 for this path (any method: a wrong one answers 405 there)."""
    adapter = app.url_map.bind("localhost")
    try:
        adapter.match(path, method)
    except NotFound:
        return False
    except (MethodNotAllowed, RequestRedirect):
        return True
    return True


def alias_path(path: str) -> str | None:
    """/api/v1/x -> /api/x (and /api/v1 -> /api); None for a path outside /api/v1."""
    if path == PREFIX:
        return "/api"
    if path.startswith(PREFIX + "/"):
        return "/api" + path[len(PREFIX) :]
    return None


class ApiV1Alias:
    """WSGI middleware: /api/v1/<rest> runs /api/<rest> unless a route is written under /api/v1 for it."""

    def __init__(self, app: Flask, wsgi_app: Callable[..., Iterable[bytes]]):
        self.app = app
        self.wsgi_app = wsgi_app

    def __call__(self, environ: dict[str, Any], start_response: Callable[..., Any]) -> Iterable[bytes]:
        path = environ.get("PATH_INFO", "")
        target = alias_path(path)
        if target is not None and not _native(self.app, path, environ.get("REQUEST_METHOD", "GET")):
            environ["PATH_INFO"] = target
            environ[ENVIRON_KEY] = True
        return self.wsgi_app(environ, start_response)


def init_app(app: Flask) -> None:
    """Install the alias (once) in front of the app's WSGI pipeline."""
    if not isinstance(app.wsgi_app, ApiV1Alias):
        app.wsgi_app = ApiV1Alias(app, app.wsgi_app)  # type: ignore[method-assign]


def api_v1() -> bool:
    """The current request came through the /api/v1 alias of an existing route."""
    return bool(request.environ.get(ENVIRON_KEY))
