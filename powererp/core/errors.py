"""One error type for the whole ERP and one handler that turns it into the API's JSON error.

Body: {"error": code, "field": field (optional), "detail": detail (optional)} with the HTTP status of the error.
An AppError is 422 by default (the request was read, a value or a rule refuses it; decision 0042); 400 is kept for a
request that cannot be read (BAD_REQUEST_CODES). Under /cgi-bin/ (the PowerWARE services, SkyAI contract) a 422 is
still answered 400, as before.
A database error raised by a statement is 409 {"error": "conflict"} when another transaction caused it (see
is_conflict), 404 when the number in the path is larger than an INTEGER id (_id_too_large), else
500 {"error": "server_error"}; the request's session is then rolled back (status >= 400).
Any other HTTP error under /api is {"error": <its name in snake case>} ("method_not_allowed" for 405), and an
unexpected exception is logged and answered 500 {"error": "server_error"}: never Flask's HTML page. The PowerWARE
services (/cgi-bin/) answer these errors with their XML ttError (error_response).
"""

from __future__ import annotations

import logging
import re

from flask import Flask, Response, current_app, jsonify, request
from sqlalchemy.exc import DBAPIError
from werkzeug.exceptions import HTTPException

logger = logging.getLogger(__name__)

# SQLSTATE of the errors that mean "another transaction changed or holds the same rows": 409 conflict, not 500
CONFLICT_STATES = frozenset(
    {
        "23505",  # unique violation
        "40001",  # serialization failure
        "40P01",  # deadlock detected
        "55P03",  # lock not available (NOWAIT, lock_timeout)
    }
)


MAX_ID = 2**31 - 1  # INTEGER, the smallest type of the id columns (the others are BIGINT)


def is_conflict(exc: BaseException) -> bool:
    """A database error caused by another transaction (see CONFLICT_STATES)."""
    orig = exc.orig if isinstance(exc, DBAPIError) else exc
    return getattr(orig, "sqlstate", None) in CONFLICT_STATES


def _id_too_large(exc: DBAPIError) -> bool:
    """PostgreSQL refused a value as out of range (22003) and the path has a number over MAX_ID (/api/invoices/2147483648,
    /api/users/99999999999999999999): no record of the column compared can have it, so 404, not a server error. Read
    only after the error: a BIGINT id over MAX_ID is compared without one and is found as usual. With a normal id in
    the path a 22003 is a real overflow: 500."""
    if getattr(exc.orig, "sqlstate", None) != "22003":
        return False
    return any(isinstance(v, int) and v > MAX_ID for v in (request.view_args or {}).values())


# The codes that stay 400 Bad Request (decision 0042): the request cannot be read (not a JSON object, a part of the
# wrong shape) or the outside mail server refused the message (not a value of the request). Every other AppError
# without its own status is 422.
BAD_REQUEST_CODES = frozenset({"invalid_body", "mail_failed"})


class AppError(Exception):
    """A business or validation error shown to the user: `code` is translated by the screens (err.<code>).
    Status: the one given, else the class's (NotFound 404), else 422 (400 for BAD_REQUEST_CODES)."""

    status = 422

    def __init__(self, code: str, field: str | None = None, status: int | None = None, detail: str | None = None):
        super().__init__(code)
        self.code = code
        self.field = field
        self.detail = detail
        if status is not None:
            self.status = status
        elif code in BAD_REQUEST_CODES and type(self).status == 422:
            self.status = 400

    def to_dict(self) -> dict:
        body = {"error": self.code}
        if self.field:
            body["field"] = self.field
        if self.detail:
            body["detail"] = self.detail
        return body


class NotFound(AppError):
    status = 404

    def __init__(self, code: str = "not_found", **kw):
        super().__init__(code, **kw)


def error_response(code: str, status: int) -> Response:
    """{"error": code} with this status; the PowerWARE services (/cgi-bin/, read by SkyAI) answer their XML ttError
    instead (<dsOutput><ttError><cErreur>code</cErreur></ttError></dsOutput>). Used by the handlers below and by
    the commit of the request (powererp.database)."""
    if request.path.startswith("/cgi-bin/"):
        xml = f'<?xml version="1.0"?>\n<dsOutput><ttError><cErreur>{code}</cErreur></ttError></dsOutput>'
        return Response(xml, status=status, mimetype="application/xml; charset=utf-8")
    response = jsonify({"error": code})
    response.status_code = status
    return response


def http_error_code(err: HTTPException) -> str:
    """The code of a Werkzeug HTTP error: its name in snake case ("Method Not Allowed" -> "method_not_allowed");
    a 500 is "server_error", as the other server errors."""
    if err.code == 500:
        return "server_error"
    name = (err.name or "error").lower()
    return re.sub(r"[^a-z0-9]+", "_", name).strip("_") or "error"


def _api_path() -> bool:
    """The paths that always answer an error body of the API: /api (JSON) and /cgi-bin/ (XML ttError)."""
    return request.path.startswith(("/api/", "/cgi-bin/")) or request.path == "/api"


def register_error_handlers(app: Flask) -> None:
    @app.errorhandler(AppError)
    def _app_error(err: AppError):
        # The PowerWARE services (/cgi-bin/, read by SkyAI) keep their 400 for a refused value (decision 0042)
        status = 400 if err.status == 422 and request.path.startswith("/cgi-bin/") else err.status
        return jsonify(err.to_dict()), status

    @app.errorhandler(404)
    def _not_found(_err):
        return jsonify({"error": "not_found"}), 404

    @app.errorhandler(413)
    def _too_large(_err):
        return error_response("too_large", 413)  # body over MAX_CONTENT_LENGTH (ERP_MAX_CONTENT_LENGTH)

    @app.errorhandler(HTTPException)
    def _http_error(err: HTTPException):
        """Any other HTTP error (405 method_not_allowed, 400 bad_request...): {"error": code} under /api, the XML
        ttError under /cgi-bin/; the other paths (the page, its files) keep Werkzeug's answer."""
        if not _api_path() or err.code is None:
            return err
        response = error_response(http_error_code(err), err.code)
        allowed = getattr(err, "valid_methods", None)  # 405: the methods the route takes
        if allowed:
            response.headers["Allow"] = ", ".join(allowed)
        return response

    @app.errorhandler(Exception)
    def _unexpected(err: Exception):
        """An error no rule expected (a bug): logged with its traceback, answered 500 server_error (JSON, or the
        XML ttError under /cgi-bin/), never Flask's HTML page; the request's session is rolled back (status >= 400).
        When Flask propagates exceptions (PROPAGATE_EXCEPTIONS, by default under TESTING or debug) it is raised
        again, as without this handler: the tests and the debugger see it."""
        propagate = current_app.config.get("PROPAGATE_EXCEPTIONS")
        if propagate or (propagate is None and (current_app.testing or current_app.debug)):
            raise err
        logger.exception("%s %s: unexpected error", request.method, request.path)
        return error_response("server_error", 500)

    @app.errorhandler(DBAPIError)
    def _database_error(err: DBAPIError):
        if is_conflict(err):
            logger.warning("%s %s: conflict: %s", request.method, request.path, err.orig)
            return error_response("conflict", 409)
        if _id_too_large(err):
            return error_response("not_found", 404)
        logger.exception("%s %s: database error", request.method, request.path)
        return error_response("server_error", 500)
