"""One error type for the whole ERP and one handler that turns it into the API's JSON error.

Body: {"error": code, "field": field (optional), "detail": detail (optional)} with the HTTP status of the error.
A database error raised by a statement is 409 {"error": "conflict"} when another transaction caused it (see
is_conflict), else 500 {"error": "server_error"}; the request's session is then rolled back (status >= 400).
"""

from __future__ import annotations

import logging

from flask import Flask, Response, jsonify, request
from sqlalchemy.exc import DBAPIError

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


def is_conflict(exc: BaseException) -> bool:
    """A database error caused by another transaction (see CONFLICT_STATES)."""
    orig = exc.orig if isinstance(exc, DBAPIError) else exc
    return getattr(orig, "sqlstate", None) in CONFLICT_STATES


class AppError(Exception):
    """A business or validation error shown to the user: `code` is translated by the screens (err.<code>)."""

    status = 400

    def __init__(self, code: str, field: str | None = None, status: int | None = None, detail: str | None = None):
        super().__init__(code)
        self.code = code
        self.field = field
        self.detail = detail
        if status is not None:
            self.status = status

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


def register_error_handlers(app: Flask) -> None:
    @app.errorhandler(AppError)
    def _app_error(err: AppError):
        return jsonify(err.to_dict()), err.status

    @app.errorhandler(404)
    def _not_found(_err):
        return jsonify({"error": "not_found"}), 404

    @app.errorhandler(413)
    def _too_large(_err):
        return error_response("too_large", 413)  # body over MAX_CONTENT_LENGTH (ERP_MAX_CONTENT_LENGTH)

    @app.errorhandler(DBAPIError)
    def _database_error(err: DBAPIError):
        if is_conflict(err):
            logger.warning("%s %s: conflict: %s", request.method, request.path, err.orig)
            return error_response("conflict", 409)
        logger.exception("%s %s: database error", request.method, request.path)
        return error_response("server_error", 500)
