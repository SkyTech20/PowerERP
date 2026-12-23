# 0044 - PowerERP is SaaS only: no single-server mode, no company-level clear or demo reset

- **Status:** Accepted (2026-12-23). Supersedes in part 0005, 0006, 0020, 0038 (§6), 0040 and 0041 (their single-mode rules and
  the reset / clear routes).
- **Date:** 2026-12-23
- **Decided by:** user (product decision, wave 8); recorded by backend-architect

## Context
PowerERP started as one ERP per client server (`ERP_TENANCY=single`, the default) and grew a SaaS mode (decisions
0038, 0040). The browser UI tests of wave 7 (report A, entry A-07; report B, entry B-10) showed what the single-server
features do in front of a SaaS client:

- **System settings** showed "Demo data / Reset demo data" and "Clear all data" to the owner of a new SaaS company.
  The server accepted both for any company administrator: one click erased or replaced every business table of the
  company. The onboarding had just said the clean / example choice "is made once".
- A trial company that chose the example data sent its quotes and invoices under the demo company's identity
  ("Érablière Démo inc.", its address, GST / QST and NEQ numbers): the demo seed replaced the company profile and the
  tax registration numbers.
- Backups dump the whole database (every account): they cannot be a company feature.

The user decided (2026-12-23) that PowerERP is pure SaaS from now on.

## Decision
1. **SaaS only.** The single-server mode (`ERP_TENANCY=single`) is retired as a product target: no new work for it.
   Its code is removed in its own wave, in this order: switch the `ERP_TENANCY` default to `saas`; move the tests to
   SaaS fixtures (most of the suite still runs single mode and must stay green until then); switch the docker default
   and `Dockerfile.demo`; then delete the single-mode branches (`config.is_saas()` checks, `single: true` menu
   entries, `ERP_API_KEY` single-tenant paths...).
2. **No company-level clear nor demo reset.** `POST /api/clear`, `POST /api/reset` and `GET /api/demo` are removed
   (routes, permissions, plan mapping, audit mapping, API docs, the System settings cards, help and i18n texts). A
   company never empties nor replaces its data from the screens or the API.
3. **The demo data life cycle stays internal.** `DataLifecycle` (powererp/modules/system) keeps `seed`, `reset`,
   `clear` and the scenarios for the start-up seed of an empty database, `ERP_RESEED`, `Dockerfile.demo` and the tests
   (`tests/conftest.py` `demo_data(app, scenario)` / `clear_data(app)` call it in one transaction).
4. **Demo data only through the onboarding, only into an empty company.** The "With example data" first session
   calls `DataLifecycle.seed_company()`: it answers **409 `demo_needs_empty_company`** (nothing loaded, the choice
   still open) when the company holds business data. The starter data of the sign-up (the reference tables, the tax
   codes and groups, the company profile: `DataLifecycle.starter()`, `STARTER_KEYS` in powererp/modules/signup) does
   not count.
5. **The demo keeps the company's identity.** `seed_company` keeps, for the tables given to
   `DataLifecycle.keep_on_demo()` (`IDENTITY` in powererp/modules/signup), the company's own values: the company
   profile's name, legal name, address, phone, e-mail, website, NEQ, logo, currency and invoice notes, and the tax
   codes' registration numbers. A demo row the company has no row for gets those fields blank. The demo company's
   name and numbers never reach a SaaS company's documents.
6. **Backups and restores are platform operations.** In SaaS mode the backup routes are the platform operator's only
   (`SAAS_PLATFORM_ENDPOINTS` in powererp/core/permissions.py: a company administrator gets 403 `forbidden`); there is
   no backup nor restore per company. The menu shows Backups only to the operator, under **Platform > Backups** (`/platform/backups`); Administration > Backups stays on a single-client server only.

## Rejected alternatives
- Hide the reset / clear cards in SaaS and keep the routes: the server would still erase a company's data on one
  request, and the screen is not a security boundary.
- Keep a per-company "Reset demo data" for trial companies: a trial user who had started typing real data would lose
  it; the onboarding choice is enough to explore, and a new company can be added to try again.
- Load the demo into a company that has data, merging the rows: codes would collide with the company's own and the
  demo documents would point to the company's records.
- Per-company backup / restore (a dump filtered by `company_id`): a restore would have to rewrite rows under RLS,
  sequences and cross-company references; the platform's database backups cover the disaster case.

## Consequences
- Earlier decisions keep their status with a "Superseded in part by 0044" note: 0005, 0006, 0020, 0038 (§6), 0040,
  0041 (single-mode rules), and the reset / clear routes of 0006 and 0020.
- New code does not add `ERP_TENANCY=single` branches; a test that needs the demo data again uses
  `conftest.demo_data(app)` / `clear_data(app)`, never an HTTP route.
- The audit labels `au.ev.reset` / `au.ev.clear` stay in the translations: older audit rows still show them.
- A later wave removes the single mode (decision point 1); until then the existing single-mode behaviour (the
  administrator's Backups screen on a single-client server) is left as it is.
