"""CRM module (docs/decisions/0039 §2, 0041 §2; plan module "crm"): leads and opportunities, their pipeline, the
masters, and the chatter and follow-ups of a lead (through the generic records of powererp/modules/records).

Masters (CRUD, /api/v1): crm/teams (+ members), crm/stages (crm.teams); crm/tags, crm/lost-reasons, utm/sources,
utm/mediums, utm/campaigns (crm.setup).
Leads (crm.pipeline):
GET  /api/v1/crm/leads ?type=&team=&stage=&salesperson=&status=&active=&q=&tag=&sort=&page=&size= (SQL paging)
POST /api/v1/crm/leads                          a lead or an opportunity (Idempotency-Key)
GET / PUT / DELETE /api/v1/crm/leads/<no>
POST /api/v1/crm/leads/<no>/stage {cStage}      drag and drop (a won stage wins it and leaving one reopens it:
                                                crm.pipeline:close, else 403 forbidden, detail close_required)
POST /api/v1/crm/leads/<no>/convert             lead -> opportunity {cTeam, cSalesperson, cCustomer, cStage}
POST /api/v1/crm/leads/<no>/win | /lose {cLostReason, cCloseNote} | /restore
GET  /api/v1/crm/leads/<no>/timeline ?before=&limit=   messages and activities, newest first
POST /api/v1/crm/leads/<no>/messages {cBody, cSubject} a note
GET / POST /api/v1/crm/leads/<no>/activities    its follow-ups / plan one {cType, cSummary, cAssignedUser,
                                                dDeadline, dRemindAt, cNote}
GET  /api/v1/crm/pipeline ?team=&salesperson=   the kanban
GET  /api/v1/crm/reports/won ?from=&to=&team=&salesperson=   the leads won (each once), per currency
Every lead route applies the caller's record scope (own / team / all, decision 0039 §5): the list, the kanban and the
won report are filtered, one lead outside it is 404. The rows of the list and the cards of the kanban carry `score` and
`iDuplicates` (the open possible duplicates of crm_data; 0 without the crm.advanced feature).
The timelines, the related panels and the owner report: insights.py; the saved views of the pipeline: ../views
(screen crm.pipeline, PIPELINE_VIEWS below).
The quotes / orders wave calls c.get("crm").for_quote(no) and .mark_won(no, order_id) (no route here).
Assignment, scoring and web-to-lead (wave W2, task C; feature crm.advanced): automation.py.
"""

from __future__ import annotations

from flask import Blueprint, Flask, jsonify, request

from powererp import schemas as S
from powererp.container import Container
from powererp.core import tenant
from powererp.core.http import json_payload
from powererp.core.idempotency import idempotent
from powererp.core.record_scope import current_record_scope
from powererp.core.security import current_can, current_username
from powererp.core.values import text
from powererp.modules.common.crud import register_crud_routes
from powererp.modules.common.registry import label_lookup
from powererp.store import store

from .. import views as saved_views
from ..records import RecordModel
from ..records import user_exists as _user_exists
from . import insights
from .automation import register_automation
from .repository import SORTS as LEAD_SORTS
from .repository import LeadRepository
from .service import (
    MODEL,
    LeadService,
    LostReasonService,
    StageService,
    TagService,
    TeamService,
    UtmService,
)

__all__ = ["LeadService", "register"]

DESC = ("cDescFR",), ("cDescEN", "cDescFR")
SEARCH = ("cCode", "cDescFR", "cDescEN")
# ---- wave W2 task B: what a saved view of the pipeline (kanban and list) may hold (decision 0041 §2.3)
PIPELINE_VIEWS = saved_views.ViewScreen(
    "crm.pipeline",
    filters={
        "mode": ("board", "list"),
        "type": S.LEAD_TYPES,
        "team": None,
        "stage": None,
        "salesperson": None,
        "status": S.LEAD_STATUSES,
        "active": ("true", "false", True, False),
        "tag": None,
        "q": None,
    },
    sorts=(*LEAD_SORTS, *(f"-{k}" for k in LEAD_SORTS)),
    columns=(
        "iNo",
        "cName",
        "cType",
        "cTeam",
        "cStage",
        "cSalesperson",
        "cCustomer",
        "dExpectedRevenue",
        "dProbability",
        "dExpectedClose",
        "cPriority",
        "cSource",
        "dCreated",
        "cStatus",
    ),
)
# ---- end task B


def register(app: Flask, c: Container) -> None:
    refs = c.get("references")
    user_exists = _user_exists(c)
    teams = c.register("crm_teams", TeamService(store("crm_teams"), refs, user_exists))
    stages = c.register("crm_stages", StageService(store("crm_stages"), refs, teams))
    tags = c.register("crm_tags", TagService(store("crm_tags"), refs))
    reasons = c.register("crm_lost_reasons", LostReasonService(store("crm_lost_reasons"), refs))
    sources = c.register("utm_sources", UtmService(store("utm_sources"), refs, "utm_source"))
    mediums = c.register("utm_mediums", UtmService(store("utm_mediums"), refs, "utm_medium"))
    campaigns = c.register("utm_campaigns", UtmService(store("utm_campaigns"), refs, "utm_campaign"))
    repo = LeadRepository()
    customers = c.get("customers")
    leads = c.register(
        "crm",
        LeadService(
            repo,
            {
                "teams": teams,
                "stages": stages,
                "tags": tags,
                "lost_reasons": reasons,
                "sources": sources,
                "mediums": mediums,
                "campaigns": campaigns,
            },
            c.get("records"),
            c.get("activities"),
            c.get("numbering"),
            {
                "user_exists": user_exists,
                "customer": customers.find,
                "currency": lambda: text(c.get("company_profile").get().get("cCurrency")) or "CAD",
                **(
                    {"contacts_limit": lambda n: c.get("usage").check_limit(tenant.company_id(), "contacts", n)}
                    if "usage" in c
                    else {}
                ),
            },
            current_username,
            lambda: current_can("crm.pipeline:close"),
        ),
    )
    # every lead route reads through the caller's record scope (own / team / all, 0039 §5; 404 outside it)
    leads.record_scope = lambda: current_record_scope(teams.teams_of)
    if "usage" in c:  # open leads with no customer count as contacts (decision 0041 §2.2)
        c.get("usage").register_counter("contacts", repo.open_prospects)
    c.get("activities").register_model(
        MODEL, RecordModel(branch_of=repo.branch_of, on_done=leads.activity_done, labels=leads.labels)
    )
    # a master a lead names cannot be deleted (409 in_use); a customer a lead names neither
    for kind, field in (
        ("crm_team", "team"),
        ("crm_stage", "stage"),
        ("crm_lost_reason", "lost_reason"),
        ("utm_source", "source"),
        ("utm_medium", "medium"),
        ("utm_campaign", "campaign"),
        ("customer", "customer"),
    ):
        refs.register(kind, lambda code, f=field: repo.uses(f, code))
    refs.register("crm_tag", repo.uses_tag)

    bp = Blueprint("crm", __name__)
    register_crud_routes(bp, "v1/crm/teams", "crm_teams", teams, SEARCH)
    register_crud_routes(bp, "v1/crm/stages", "crm_stages", stages, (*SEARCH, "cTeam"))
    register_crud_routes(bp, "v1/crm/tags", "crm_tags", tags, SEARCH)
    register_crud_routes(bp, "v1/crm/lost-reasons", "crm_lost_reasons", reasons, SEARCH)
    register_crud_routes(bp, "v1/utm/sources", "utm_sources", sources, SEARCH)
    register_crud_routes(bp, "v1/utm/mediums", "utm_mediums", mediums, SEARCH)
    register_crud_routes(bp, "v1/utm/campaigns", "utm_campaigns", campaigns, SEARCH)

    @bp.route("/api/v1/crm/leads", methods=["GET"])
    def leads_list():
        page = leads.search(request.args)
        res = jsonify(page)
        res.headers["X-Total-Count"] = str(page["total"])
        return res

    @bp.route("/api/v1/crm/leads", methods=["POST"])
    @idempotent
    def leads_create():
        return jsonify(leads.create(json_payload())), 201

    @bp.route("/api/v1/crm/leads/<int:no>", methods=["GET", "PUT", "DELETE"])
    def lead_item(no):
        if request.method == "GET":
            return jsonify(leads.item(no))
        if request.method == "DELETE":
            leads.delete(no)
            return jsonify({"ok": True})
        return jsonify(leads.update(no, json_payload()))

    @bp.route("/api/v1/crm/leads/<int:no>/stage", methods=["POST"])
    @idempotent
    def lead_stage(no):
        return jsonify(leads.move(no, text(json_payload().get("cStage"))))

    @bp.route("/api/v1/crm/leads/<int:no>/convert", methods=["POST"])
    @idempotent
    def lead_convert(no):
        return jsonify(leads.convert(no, json_payload()))

    @bp.route("/api/v1/crm/leads/<int:no>/win", methods=["POST"])
    @idempotent
    def lead_win(no):
        return jsonify(leads.win(no))

    @bp.route("/api/v1/crm/leads/<int:no>/lose", methods=["POST"])
    @idempotent
    def lead_lose(no):
        body = json_payload()
        return jsonify(leads.lose(no, text(body.get("cLostReason")), text(body.get("cCloseNote"))))

    @bp.route("/api/v1/crm/leads/<int:no>/restore", methods=["POST"])
    @idempotent
    def lead_restore(no):
        return jsonify(leads.restore(no))

    @bp.route("/api/v1/crm/leads/<int:no>/timeline")
    def lead_timeline(no):
        return jsonify(leads.timeline(no, request.args))

    @bp.route("/api/v1/crm/leads/<int:no>/messages", methods=["POST"])
    @idempotent
    def lead_message(no):
        return jsonify(leads.note(no, json_payload())), 201

    @bp.route("/api/v1/crm/leads/<int:no>/activities", methods=["GET"])
    def lead_activities(no):
        return jsonify({"items": leads.lead_activities(no)})

    @bp.route("/api/v1/crm/leads/<int:no>/activities", methods=["POST"])
    @idempotent
    def lead_activity_create(no):
        return jsonify(leads.plan_activity(no, json_payload())), 201

    @bp.route("/api/v1/crm/pipeline")
    def crm_pipeline():
        return jsonify(leads.pipeline(text(request.args.get("team")), text(request.args.get("salesperson"))))

    @bp.route("/api/v1/crm/reports/won")
    def crm_won_report():
        return jsonify(leads.won_report(request.args))

    register_automation(bp, c, leads, teams, sources)
    app.register_blueprint(bp)
    # ---- wave W2 task B: timelines, related panels, owner report; saved views of the pipeline
    insights.register(app, c, leads, repo, teams)
    views = saved_views.register(app, c, teams.teams_of, lambda code: teams.find(code) is not None)
    views.register_screen(PIPELINE_VIEWS)
    # ---- end task B
    lookups = c.get("lookups")
    for kind, service in (
        ("crm_teams", teams),
        ("crm_stages", stages),
        ("crm_tags", tags),
        ("crm_lost_reasons", reasons),
        ("utm_sources", sources),
        ("utm_mediums", mediums),
        ("utm_campaigns", campaigns),
    ):
        lookups.register(kind, label_lookup(service, *DESC, keep=lambda r: r.get("lActive")))
    lifecycle = c.get("lifecycle")
    for service, key in (
        (teams, "crm_teams"),
        (stages, "crm_stages"),
        (tags, "crm_tags"),
        (reasons, "crm_lost_reasons"),
        (sources, "utm_sources"),
        (mediums, "utm_mediums"),
        (campaigns, "utm_campaigns"),
    ):
        lifecycle.add(service.repo, key, [])
    # the leads with their messages and activities: emptied by a reset of the demo data and by a clear
    lifecycle.add_dataset({"crm_leads": []}, lambda _data: leads.clear(), leads.clear, lambda: repo.count() > 0)
