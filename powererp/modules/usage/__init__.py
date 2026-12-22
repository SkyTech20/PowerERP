"""Usage module (docs/decisions/0040 §6, task T5): the meters of a company (quotes, invoices, AI runs), its count
limits (contacts), the packs' buckets and the stale-reservation job. The service is the container's "usage" (see
service.py for its calls); the other modules call it inside their own transaction.

Account (any user of the company; the current company of the context):
  GET /api/account/usage?meter=&page=&size=   the usage summary, the count limits, the buckets of now, the events
Job "usage.release_stale" (every minute, the process that holds the scheduler): the reservations older than 15
minutes come back. Outbox event "usage.warning" (80% of a meter): handled here by a log line; the mail to the owner
comes with the screens of T10 (they replace the handler: c.get("outbox_handlers").unregister / register).
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from flask import Blueprint, Flask, jsonify, request

from powererp import config, database
from powererp.container import Container
from powererp.core import capabilities, outbox, tenant
from powererp.core.values import text

from .repository import UsageRepository
from .service import (
    DOCUMENT_METERS,
    METERS,
    STALE_AFTER,
    WARNING_EVENT,
    UsageService,
    add_months,
    anniversary_period,
    month_period,
)

__all__ = [
    "DOCUMENT_METERS",
    "METERS",
    "UsageRepository",
    "UsageService",
    "add_months",
    "anniversary_period",
    "month_period",
    "register",
]

logger = logging.getLogger(__name__)
STALE_EVERY = 60  # seconds


def _int_arg(name: str, default: int) -> int:
    try:
        return int(request.args.get(name, default))
    except ValueError:
        return default


def run_stale(usage: UsageService) -> int:
    """One run of the stale-reservation job, in a transaction of its own (a platform job: every company)."""
    if not config.is_saas():
        return 0
    with database.unit_of_work():
        return usage.release_stale(STALE_AFTER)


def _warning_logged(event: outbox.Event) -> None:
    logger.info(
        "usage: company %s reached 80%% of %s (%s)", event.company_id, event.payload.get("meter"), event.payload
    )


def _contacts_of(usage: UsageService) -> Callable[[int], int]:
    """The "contacts" counter of the capability service: the modules' counters read the tenant's company."""

    def counted(company_id: int) -> int:
        t = tenant.peek()
        if t is not None and t.company_id == company_id:
            return usage.used_of("contacts")
        with tenant.use(company_id):
            return usage.used_of("contacts")

    def count(company_id: int) -> int:
        try:
            database.current()
        except RuntimeError:  # read outside a unit of work (a script, a test): one of its own
            with database.unit_of_work():
                return counted(company_id)
        return counted(company_id)

    return count


def register(app: Flask, c: Container) -> None:
    usage = c.register("usage", UsageService(UsageRepository()))
    # the meters and the contacts of the capability service (0040 §6-§7): one count, one allowance
    capabilities.register_meter(usage)
    capabilities.register_counter("contacts", _contacts_of(usage))
    c.get("jobs").add("usage.release_stale", lambda: run_stale(usage), every=STALE_EVERY)
    c.get("outbox_handlers").register(WARNING_EVENT, _warning_logged)

    bp = Blueprint("usage", __name__)

    @bp.route("/api/account/usage")
    def account_usage():
        return jsonify(
            usage.account_usage(
                tenant.company_id(),
                text(request.args.get("meter")).strip(),
                _int_arg("page", 1),
                _int_arg("size", 25),
            )
        )

    app.register_blueprint(bp)
