/* PowerERP: CRM masters, list / form definitions (decisions 0039 §2 and task 9, 0041 §2): the generic screens.
   - CRM > Sales teams (crm.teams): the teams (leader, members and their capacity, "use leads") and the stages of the
     pipeline (a stage of one team, or of every team when its team is empty; won, folded, default probability).
   - CRM > CRM setup (crm.setup): tags, loss reasons, the UTM sources / mediums / campaigns, the activity types. */
import { esc, t, yesNo } from "../core.js";
import { probText } from "../screens/crm-common.js";
import { RES } from "../registry.js";
import { TABSETS } from "../views.js";
import { descCol, dl, opts } from "./inventory.js";

// The tab sets of the two screens (registered here: views.js keeps the tab sets of the other modules)
Object.assign(TABSETS, {
  crmteams: [["crmteams", "crm.tab.teams"], ["crmstages", "crm.tab.stages"]],
  crmsetup: [["crmtags", "crm.tab.tags"], ["crmlost", "crm.tab.lost"], ["utmsources", "crm.tab.sources"], ["utmmediums", "crm.tab.mediums"],
    ["utmcampaigns", "crm.tab.campaigns"], ["acttypes", "crm.tab.actTypes"],
    // assignment, scoring and web form (wave W2 task C): hand-written tabs (screens/crm-setup.js, R.screen)
    ["crmassign", "crm.tab.assign"], ["crmscoring", "crm.tab.scoring"], ["crmwebform", "crm.tab.webForm"]],
});

export const ACTIVITY_CATEGORIES = ["todo", "call", "meeting", "email", "deadline", "upload"];
const active = { f: "lActive", l: "opt.active", fmt: yesNo };
const activeFilter = { f: "lActive", l: "opt.active", options: [["true", "common.yes"], ["false", "common.no"]] };
const label = (r) => `${r.cCode} — ${dl(r, "cDesc")}`;
const descFields = [{ f: "cDescFR", l: "f.cDescFR", req: true, span: 2 }, { f: "cDescEN", l: "f.cDescEN", span: 2 }];

// A simple code list of the CRM setup (code, FR / EN names, active)
const codeList = (key, api, route, one, extra = {}) => ({
  api, route, tabset: "crmsetup", title: "crm.setup.title", sub: "crm.setup.subtitle", one, newTitle: one.replace(/\.one$/, ".new"), id: (r) => r.cCode, label, sort: "cCode",
  cardFields: ["cDescFR", "lActive"],
  columns: [{ f: "cCode", l: "f.cCode" }, descCol("cDesc"), active],
  filters: [activeFilter],
  defaults: { lActive: true },
  sections: [{ t: "common.general", fields: [{ f: "cCode", l: "f.cCode", req: true, key: true }, { f: "lActive", l: "opt.active", type: "check" }, ...descFields] }],
  ...extra,
});

Object.assign(RES, {
  crmteams: {
    api: "v1/crm/teams", route: "/crm/teams", tabset: "crmteams", title: "crm.teams.title", sub: "crm.teams.subtitle",
    one: "crm.team.one", newTitle: "crm.team.new", id: (r) => r.cCode, label, sort: "iSeq",
    cardFields: ["cDescFR", "cLeader", "lUseLeads", "lActive"],
    columns: [
      { f: "cCode", l: "f.cCode" }, descCol("cDesc"), { f: "cLeader", l: "crm.team.cLeader" }, { f: "iSeq", l: "crm.f.iSeq", n: true },
      { f: "lUseLeads", l: "crm.team.lUseLeads", fmt: yesNo }, active,
    ],
    filters: [activeFilter],
    defaults: () => ({ lActive: true, lUseLeads: true, iSeq: 10, members: [] }),
    sections: [
      { t: "common.general", fields: [
        { f: "cCode", l: "f.cCode", req: true, key: true }, { f: "iSeq", l: "crm.f.iSeq", type: "number", int: true, help: "crm.f.iSeq.help" },
        { f: "lActive", l: "opt.active", type: "check" }, { f: "lUseLeads", l: "crm.team.lUseLeads", type: "check", help: "crm.team.lUseLeads.help" },
        ...descFields,
        { f: "cLeader", l: "crm.team.cLeader", help: "crm.team.cLeader.help" },
        { f: "dMonthlyTarget", l: "crm.team.dMonthlyTarget", type: "number", help: "crm.team.dMonthlyTarget.help" },
        { f: "cAlias", l: "crm.team.cAlias", help: "crm.team.cAlias.help" },
        { f: "lAssignEnabled", l: "crm.team.lAssignEnabled", type: "check", help: "crm.team.lAssignEnabled.help" },
      ] },
    ],
    grids: [
      { key: "members", title: "crm.team.members", help: "crm.team.members.help",
        cols: [
          { f: "cUser", l: "crm.team.cUser", w: "w-md" }, { f: "iCapacity", l: "crm.team.iCapacity", w: "w-sm", n: true },
          { f: "lPaused", l: "crm.team.lPaused", w: "w-xs", type: "check" }, { f: "lActive", l: "opt.active", w: "w-xs", type: "check" },
        ],
        newLine: () => ({ cUser: "", iCapacity: 0, lPaused: false, lActive: true }) },
    ],
  },
  crmstages: {
    api: "v1/crm/stages", route: "/crm/stages", tabset: "crmteams", title: "crm.teams.title", sub: "crm.teams.subtitle",
    one: "crm.stage.one", newTitle: "crm.stage.new", id: (r) => r.cCode, label, sort: "iSeq",
    cardFields: ["cDescFR", "cTeam", "lWon", "dDefaultProbability"],
    columns: [
      { f: "cCode", l: "f.cCode" }, descCol("cDesc"), { f: "cTeam", l: "crm.stage.cTeam", fmt: (v) => (v ? esc(v) : `<span class="muted">${esc(t("crm.stage.everyTeam"))}</span>`) },
      { f: "iSeq", l: "crm.f.iSeq", n: true }, { f: "dDefaultProbability", l: "crm.stage.dDefaultProbability", n: true, fmt: (v) => esc(probText(v)) },
      { f: "lWon", l: "crm.stage.lWon", fmt: yesNo }, { f: "lFold", l: "crm.stage.lFold", fmt: yesNo }, active,
    ],
    filters: [{ f: "cTeam", l: "crm.stage.cTeam", lookup: "crm_teams" }, activeFilter],
    defaults: { lActive: true, iSeq: 10, lWon: false, lFold: false },
    sections: [
      { t: "common.general", fields: [
        { f: "cCode", l: "f.cCode", req: true, key: true }, { f: "cTeam", l: "crm.stage.cTeam", lookup: "crm_teams", help: "crm.stage.cTeam.help" },
        { f: "iSeq", l: "crm.f.iSeq", type: "number", int: true, help: "crm.stage.iSeq.help" }, { f: "lActive", l: "opt.active", type: "check" },
        ...descFields,
        { f: "dDefaultProbability", l: "crm.stage.dDefaultProbability", type: "number", help: "crm.stage.dDefaultProbability.help" },
        { f: "lWon", l: "crm.stage.lWon", type: "check", help: "crm.stage.lWon.help" },
        { f: "lFold", l: "crm.stage.lFold", type: "check", help: "crm.stage.lFold.help" },
        { f: "cRequirements", l: "crm.stage.cRequirements", type: "textarea", span: 4, help: "crm.stage.cRequirements.help" },
      ] },
    ],
  },
  crmtags: codeList("crmtags", "v1/crm/tags", "/crm/setup/tags", "crm.tag.one", {
    menu: "/crm/setup",
    columns: [{ f: "cCode", l: "f.cCode" }, descCol("cDesc"), { f: "iColor", l: "crm.tag.iColor", n: true }, active],
    defaults: { lActive: true, iColor: 0 },
    sections: [{ t: "common.general", fields: [
      { f: "cCode", l: "f.cCode", req: true, key: true }, { f: "iColor", l: "crm.tag.iColor", type: "number", int: true, help: "crm.tag.iColor.help" },
      { f: "lActive", l: "opt.active", type: "check" }, ...descFields,
    ] }],
  }),
  // CRM automation (wave W2 task C): settings screens, not lists (router.js: R.screen opens screens/crm-setup.js)
  crmassign: { route: "/crm/setup/assignment", tabset: "crmsetup", title: "crm.setup.title", sub: "crm.setup.subtitle", screen: "crm-automation", noNew: true },
  crmscoring: { route: "/crm/setup/scoring", tabset: "crmsetup", title: "crm.setup.title", sub: "crm.setup.subtitle", screen: "crm-automation", noNew: true },
  crmwebform: { route: "/crm/setup/web-form", tabset: "crmsetup", title: "crm.setup.title", sub: "crm.setup.subtitle", screen: "crm-automation", noNew: true },
  crmlost: codeList("crmlost", "v1/crm/lost-reasons", "/crm/setup/lost-reasons", "crm.lost.one"),
  utmsources: codeList("utmsources", "v1/utm/sources", "/crm/setup/sources", "crm.source.one"),
  utmmediums: codeList("utmmediums", "v1/utm/mediums", "/crm/setup/mediums", "crm.medium.one"),
  utmcampaigns: codeList("utmcampaigns", "v1/utm/campaigns", "/crm/setup/campaigns", "crm.campaign.one"),
  acttypes: codeList("acttypes", "v1/activity-types", "/crm/setup/activity-types", "crm.actType.one", {
    cardFields: ["cDescFR", "cCategory", "iDelayDays", "lActive"],
    columns: [
      { f: "cCode", l: "f.cCode" }, descCol("cDesc"), { f: "cCategory", l: "crm.actType.cCategory", fmt: (v) => esc(t("crm.cat." + v)) },
      { f: "iDelayDays", l: "crm.actType.iDelayDays", n: true }, { f: "cNextType", l: "crm.actType.cNextType" }, active,
    ],
    defaults: { lActive: true, cCategory: "todo", iDelayDays: 0, cDelayFrom: "today" },
    sections: [{ t: "common.general", fields: [
      { f: "cCode", l: "f.cCode", req: true, key: true },
      { f: "cCategory", l: "crm.actType.cCategory", type: "select", options: opts("crm.cat.", ACTIVITY_CATEGORIES) },
      { f: "lActive", l: "opt.active", type: "check" }, ...descFields,
      { f: "iDelayDays", l: "crm.actType.iDelayDays", type: "number", int: true, help: "crm.actType.iDelayDays.help" },
      { f: "cDelayFrom", l: "crm.actType.cDelayFrom", type: "select", options: opts("crm.delayFrom.", ["today", "previous_deadline"]) },
      { f: "cNextType", l: "crm.actType.cNextType", lookup: "activity_types", help: "crm.actType.cNextType.help" },
      { f: "cDefaultUser", l: "crm.actType.cDefaultUser", help: "crm.actType.cDefaultUser.help" },
    ] }],
  }),
});
