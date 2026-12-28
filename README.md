# PowerERP

A small PowerERP-like ERP for demos and tests.

- The full ERP menu is visible (General Ledger, Accounts Payable, Purchasing, Accounts Receivable, Sales, Inventory, Production, HR / Payroll, Fixed Assets, Projects, CRM, Reports, Administration), but only these modules work:
  - **GL Accounts / Cost Centers**
  - **Suppliers**
  - **Invoices** (supplier / AP invoices, with lines, GL and cost center)
  - **Purchase orders** (with lines)
  - **Receptions** (with lines; picking a PO pre-fills the supplier and the lines; **Check** / **Put in stock** brings the goods into the stock with their lot, the supplier's lot, expiry and location)
  - **Inventory** (see [Products, taxes and inventory](#products-taxes-and-inventory))
  - **Administration → Taxes** (tax codes and tax groups)
  - **Sales → Customers, Price lists, Invoices** (see [Sales](#sales))
- Each working module has a maintenance screen: list, search, sort, filter, create, edit, delete.
- **English / French** toggle in the top bar (remembered in the browser and per user).
- **Login and users:** every screen needs a login. **Administration → Users** (administrators only) creates, edits, deactivates and deletes users (username, name, email, role *Administrator* / *User*, language, password). Each user changes their own password by clicking their name in the top bar.
- **SkyAI integration:** the ERP serves the PowerERP web services (PowerWARE-compatible format) that SkyAI calls (same paths, parameters and XML as the PowerWARE web services and the SkyAI mock API). SkyAI reads suppliers, GL accounts, POs and receptions from the ERP, and the invoice it creates at the end of its process shows up in **Invoices** (source "SkyAI").
- **PostgreSQL database** (`DATABASE_URL`): users, settings and all ERP data are saved there and survive a restart. The schema is created and migrated by Alembic (`migrations/`) when the ERP starts. An empty database is seeded from `data/demo/` and `data/maple/` (fictitious data; see *Data files* below). Every area is in relational tables (company_id on each, codes unique per company, one transaction per request); the stock balances are updated with each movement, one movement per product at a time. `legacy_datasets` only receives the JSON of older databases, which is moved into the tables once at start-up. The demo data set is *Maple products* (the default), *SkyAI (purchasing, no production)* or *Manufacturing (paper, bakery, metal)* (`ERP_SCENARIO`). PowerERP is SaaS only (decision 0044): the screens can no longer reset nor clear the data of a company (the old `POST /api/reset`, `POST /api/clear` and **System settings → Reset demo data / Clear all data** are gone); a new company chooses the example data once, in its onboarding, and only while it holds no data of its own. To start a demo server over, use `ERP_RESEED=<new token>` or drop and re-create the database.
- Taxes: on purchase orders and receptions, the server calculates the TPS / TVQ (docs/decisions/0023): each line from its product's purchase tax group (ZERO: none, QC: TPS + TVQ...); the freight and the lines without a group at 5 % / 9.975 % when the supplier has a TPS / TVQ number (supplier form, Terms & taxes); a supplier without a number charges none. The form asks the server again (`POST /api/purchase-orders/calc`, `/api/receptions/calc`) when the supplier, the date, a line or the freight changes; every save from the screens calculates them again (an existing PO or reception shows them when it opens; a tax without a rate at the date is shown under the totals). Existing records keep their stored taxes until they are saved again; the SkyAI web services keep the taxes they send, and `apCreatePO.p` (which sends none) uses the same rule.
- Demo dataset: with `ERP_DATASET=demo` (set by `docker\rebuild.ps1 -DemoData` / `rebuild.sh --demo-data`) the ERP loads the fictitious French data in `data/demo/` (the default too when the real data files are not there, see *Data files*): GL accounts, cost centers, 5 suppliers and no invoices. It covers the 5 demo scenarios, and the matching invoice PDFs (in French) are in `demo-invoices/`:

  | # | Scenario | Supplier | Invoice | Data in the ERP |
  |---|---|---|---|---|
  | 1 | With PO, one reception | LUMPRO | LP-88310 | PO 500201 + reception 700201 |
  | 2 | With PO, reception missing | PAPCEN | PC-20511 | PO 500301 only; register the reception during the demo |
  | 3 | Without PO | HORIZN | H-2026-1042 | Supplier only |
  | 4 | With PO, PO and reception missing | SECNOR | SN-7742 | Supplier only; register PO 500401 and its reception during the demo |
  | 5 | With PO, two receptions | TECBUR | TB-24518 | PO 500101 + receptions 700101 and 700102 |

The demo data uses the same field names as the PowerWARE / SkyAI feeds (`cCode`, `cCC1`, `ttPOheader`, `NoReception`, ...).

### Data files

| Files | Content | In git / in the images |
|---|---|---|
| `data/demo/` | fictitious demo company (SkyAI scenarios, `history.json`) | yes |
| `data/maple/` | fictitious maple products company (the default scenario, `tools/make_maple_data.py`) | yes |
| `data/inventory.json`, `data/production.json`, `data/sales.json` | fictitious products, taxes, shop floor, customers, shared by the scenarios | yes |
| `data/suppliers.json`, `purchase_orders.json`, `receptions.json`, `gl_accounts.json`, `cost_centers.json` | the "full" dataset: **a client's real data** (suppliers, QST numbers, buyers, GL and cost centers) | **no** (`.gitignore`, `.dockerignore`) |

The real data files stay on the PC of whoever has them (`docs/decisions/0015`). When all five are in `data/`, the
default dataset (`ERP_DATASET` empty or `default`) uses them; when one is missing (a fresh clone, every Docker image),
it falls back to `data/demo/`. The tests always use `data/demo/`. Never commit them, copy them into an image or push
an image built with them. Note on the history: migration `0016` dropped `products.type` without converting it (see
`docs/decisions/0015`).

## Purchase orders for SkyAI requisitions

SkyAI's **Offer** template (an internal purchase requisition) chooses the best supplier of each item itself, from its own purchase history (Configuration > Supplier selection in SkyAI). The ERP only creates one PO per chosen supplier:

| Service | Use |
|---|---|
| `POST .../SkyAI/apCreatePO.p` | JSON `{requisitionNumber, supplierCode, requester, requiredDate, lines: [{productCode, description, quantity, unitCost}]}`. Creates one PO (numbers from 500501, source "SkyAI"); without `unitCost` the supplier's last price is used. Called again for the same requisition and supplier, it returns the existing PO. Demo only: the client's ERP will have its own PO creation route. |

- **Demo history:** `data/demo/history.json` (generated by `tools/make_history_data.py`) adds aluminium, fastener and paper suppliers (ALUQC, METALX, ALCOR, VISNOR, FIXPRO, BUREXP, plus PAPCEN) with 12 months of received and invoiced POs. A database seeded before this file existed is re-seeded once with it (ERP data only; users are kept). SkyAI's demo purchase history is built from the same file (`InvoiceBackend/app/scripts/make_offer_demo_history.py`).

## Products, taxes and inventory

`powererp/modules/inventory` (and taxes / catalog), seeded from `data/inventory.json` (both datasets): taxes, 10 units, 9 categories, 16 products (the items of the demo POs, aluminium and fasteners), 3 warehouses, 9 locations in ENT-01, reorder parameters and opening stock.

- **Administration → Taxes:** *tax codes* (TPS, TVQ, TVH-ON, TVH-NS) with their rate history (e.g. TVQ 9.5 % in 2012, 9.975 % since 2013), registration number, GL accounts and % recoverable; *tax groups* (QC = TPS + TVQ, TPS, ON, NS, EXO exempt, ZERO zero-rated), with the order and the "tax on tax" option. Other screens store only the group code and call `GET /api/tax-groups/<code>/calc`. The purchase orders and receptions (and the POs created by Replenishment) use the product's purchase tax group.
- **Inventory → Products:** identification (FR / EN descriptions, type, status, category, brand, barcode, manufacturer, links), units (stock / purchase / sales, converted with the unit conversions: the product's own or the general ones) and dimensions, costs (moving average or standard, last cost) and 5 prices, tax groups and eco fee, GL accounts (sales, purchases, inventory, cost of sales) and cost center, inventory flags (lot, serial, expiry, default warehouse, ABC, stock out order FEFO / FIFO / LIFO), logistics (HS code, country of origin, warranty...) and the suppliers (item number, price per purchase unit, lead time, minimum, preferred).
- **Warehouses / locations:** a location is zone > aisle > rack > level > bin (code built as `A-03-02-B`), with a type (picking, reserve, receiving, shipping...), capacity, mixing rules, blocked flag and picking order. A warehouse can also work without locations.
- **Stock movements:** receipt, issue, transfer, adjustment, count, reservation; never changed once posted. Balances (on hand, reserved, available) are calculated from them, by product + warehouse + location + lot / serial. The rules: no negative stock (unless the warehouse allows it), blocked locations, lot / serial / expiry required when the product asks for them, a serial number in stock once, locations that take one product or one lot.
- **Valuation:** moving average cost per product, updated by each receipt; the value of each movement is kept.
- **Replenishment:** available + on order (open POs, not received) at or below the reorder point → suggested quantity up to the maximum (or the order quantity), rounded to the supplier minimum and to purchase units; selected lines become one PO per supplier.
- **Physical count:** the sheet is built from the stock (whole warehouse or a location / product prefix, for cycle counts), the counted quantities are entered, and posting creates the adjustments (all or nothing).

**WMS later:** locations already carry what a WMS needs (type, capacity, mixing rules, blocked, picking order) and all stock is by location; a WMS would add tasks (put-away, picking, replenishment of picking locations) on top of the movements.

- **Receptions into the stock** (`powererp/modules/purchasing/receiving.py`): `POST /api/receptions/<no>/check` lists what each line will put into the stock and what must be fixed, without changing anything; `POST /api/receptions/<no>/post` (permission `pur.receptions:post`) posts one IN movement per line (document REC, the reception number, at the line's unit cost) and locks the reception. Empty fields are proposed: lot `<reception>-<line>` for a lot-controlled product, expiry = reception date + shelf life, location = the product's default location in the warehouse, else the receiving location (also when the default location holds another lot). The supplier's lot (`cSupplierLot`) is kept on the line and in the movement's comment, for the traceability one step back.

Not done yet: supplier invoices do not move the stock, there is no FIFO costing, and stock is not posted to the GL.

## Production

`powererp/modules/production`, built step by step, master data first (plan: `Docs/PowerERP-Cadastros-Plano.md` in the Workflow folder). The goal is a generic module for paper, food, metal and other plants: recipes with step-by-step instructions, full lot traceability, shop floor reporting and scheduling ready for operations research.

- **P1 (done): Production → Production setup.** The reference lists of the shop floor, seeded from `data/production.json` with examples from a paper mill, a bakery and a metal shop:
  - **Capabilities:** what a resource can do (cutting, baking, CNC machining...). An operation will ask for a capability, so any resource that has it can run the operation.
  - **Setup families:** products that change over alike. The setup matrix (M1) will give the minutes from one family to another.
  - **Downtime reasons:** grouped by TPM loss. Planned stops (breaks, preventive maintenance) do not count in the OEE.
  - **Scrap reasons:** grouped by cause.
- Production never changes the stock itself: it posts stock movements (`cDocType` `PROD`) through the stock service, so every stock rule applies.
- **P2 (done): Production → Calendars.** The working time of the plant:
  - **Shift schedules:** the shifts of each weekday (start, end, break). A shift ending at or before its start ends the next day (22:00 to 06:00) and counts on the day it starts. Shifts cannot overlap, also across midnight.
  - **Holidays and exceptions:** a date that is closed or has other hours (overtime, short day), for one calendar or for all of them (`*`).
  - The calendar screen previews the available hours of a week. `GET /api/calendars/<code>/availability?from=&to=` gives the minutes per day. Work centers and resources (P3, P4) will use them, and so will the scheduler.
  - Demo: a paper mill on 3 shifts, 24/7; a bakery on 2 shifts, Monday to Saturday; a metal shop on 1 shift, Monday to Friday; Québec holidays.
- **P3 (done): Production → Work centers.** A group of machines, a line, a labour team or a subcontractor doing the same work:
  - calendar, finite or infinite capacity, efficiency % and utilization % (capacity = calendar time × utilization);
  - hourly rates (setup, run, overhead) and cost center;
  - staging and output locations;
  - default queue and move times.
  - A subcontractor needs a supplier and no calendar. A calendar used by a work center cannot be deleted.
  - The screen previews the hours and the capacity of a week (`GET /api/work-centers/<code>/availability`).
- **P4 (done): Production → Resources.** The machines, lines, stations and teams that do the work, in a work center:
  - own calendar (or the work center's), speed factor (1.2 = 20 % faster), parallel orders (trays in an oven);
  - **capabilities** with a preference: `GET /api/capabilities/<code>/resources` gives the resources able to run an operation, preferred first;
  - **attributes** with limits (width, knives, temperature), the **parts of the machine** (to say where a stop was), and the **planned downtime** (preventive maintenance);
  - available time = calendar − planned downtime; capacity = available × utilization of the work center × parallel orders (`GET /api/resources/<code>/availability`);
  - the work center screen lists its resources. What a resource uses (work center, calendar, capabilities, downtime reasons) cannot be deleted.
- **P5 (done): Production → Standard operations.** The catalog the recipe operations start from (Epicor OpMaster):
  - where it runs: a work center, or a capability (any resource that has it); or subcontracted to a supplier, with a cost per unit and a lead time;
  - the standard time: setup minutes, and a run time in minutes per unit, units per hour or minutes per lot; the crew; a reporting point flag; an FR/EN instruction;
  - `GET /api/operations/<code>/time?qty=&lot=&resource=`: setup + run minutes of a quantity, at the standard or on a resource (time / speed of the resource / efficiency of its work center). The screen has the calculator.
- **P6 (done): Production → Setup matrix.** The changeover time from one setup family to another, for a work center or a resource (a resource's matrix replaces its work center's):
  - lines from family → to family (`*` = any), with minutes, cost and scrap;
  - lookup: the resource's matrix, then the work center's; in each one the exact pair, then (from, `*`), (`*`, to), (`*`, `*`); not in a matrix: same family = 0, else the setup of the operation;
  - `GET /api/setup-changeover?from=&to=&resource=|workCenter=&default=` gives the changeover and the rule used; the screen shows the family × family grid (`/api/setup-matrices/<scope>/<code>/grid`).
  - This is the sequence-dependent setup the OR scheduler (M6) will optimize.
- **P7 (done): Production → Manufactured items**, and the **Manufacturing** tab of Inventory → Products. Kept by Production in its own table (`/api/product-mfg/<product>`), deleted with the product:
  - make / buy / both, phantom, setup family (which line of the setup matrix applies);
  - manufacturing lot: minimum, multiple, lead time;
  - traceability: none, by lot or by serial number (the product's inventory controls must allow it);
  - attributes (width, basis weight, colour...).
  - The production demo adds its items to the item master (`data/production.json` → `inventory`): pulp, parent rolls and paper towels; flour, yeast and breads; steel tube, powder paint, an aluminium bracket and a welded frame.
- **P8 (done): Production → Recipes.** How each product is made, for a base quantity (product + revision):
  - **operations** in order: from a standard operation (its values fill the empty fields), on a work center, a resource or a capability, or subcontracted; setup and run time, crew, minimum / maximum wait after it (proofing, curing), predecessors for operations in parallel;
  - **materials**: quantity for the base, scrap %, fixed per batch, the operation where it is consumed, issue (manual, backflush, picking list);
  - **co-products and by-products** with their share of the cost; batch size, yield, process type (discrete, batch, continuous);
  - `GET /api/recipes/<product>/<revision>/explode?qty=`: materials scaled, the time of each operation on its resource (a capability is estimated on the preferred resource), the estimated cost (materials + work center rates; labour x crew), and warnings when a product attribute is outside a resource's limits.
  - Only made products have recipes; what a recipe uses (products, operations, resources...) cannot be deleted.
  - Demo: parent roll and paper towels, white bread and seed bread, machined bracket and welded frame.
- **P9 (done): the steps of each operation** ("the recipe step by step"), on the **Steps** and **Operator view** tabs of a recipe:
  - kinds: instruction, add a material (weigh, scan the lot), set a parameter, measure, check, timer, report the production, second signature;
  - one value per step, with a code, a type (number, text, yes / no, list, photo), a target and limits; **critical** steps out of limits block, warn or hold the lot; frequency (once, every N units / minutes, each lot); a condition on an earlier value (`TEMP_PATE < 24`); attachment, required role;
  - `POST /api/recipes/<product>/<revision>/steps/check {iOpSeq, iStep, value}` checks a value against the step (what the shop floor screen will call); the Operator view shows the steps as cards and tests values.
- **P10 (done): versions and approval of the recipes** (tab **Versions and history**, and the actions of the recipe screen):
  - draft → in review → approved → obsolete (a review can be sent back to draft with a comment); only a draft is edited or deleted; approving and making obsolete need administrator rights;
  - the approved version becomes the product's **default**; validity dates; `GET /api/products/<code>/recipe?date=` gives the version new orders use that day;
  - **new version from** any version (next revision letter, reason), **history** of every change (who, when, comment), **comparison** of two versions (`GET /api/recipes/<product>/compare?a=&b=`: header, materials, operations, steps, outputs).
  - Demo: every recipe approved; a revision B of the white bread (less salt) waits for approval.
- The master data of Production (P1 to P10) is complete. Next, when Mohamed decides: operators and skills (P11), then shop floor and scheduling.
- **M3a (done): Production → Production orders** (`/api/production-orders/<no>`): what to make, how much, in which warehouse and when, from an approved recipe (the revision given, else the default one valid on the start date; `GET /api/lookups/approved_revisions?product=`):
  - the materials (stock units, scrap included), the operations (time on their resource) and the estimated cost are the recipe exploded for the quantity, recalculated on every change of a draft (`POST /api/production-orders/calc`: a product just picked takes the base quantity of its recipe);
  - the available stock of each material in the warehouse (on hand − reserved, expired lots excluded) and the shortages are shown; they warn, they do not block;
  - draft → released (the recipe is checked again) → in progress → completed → closed; draft / released → cancelled; released → draft while nothing was issued (`POST /api/production-orders/<no>/{release,unrelease,cancel}`, permission `prod.orders:release`); completed → in progress again with `reopen`; `POST /api/production-orders/<no>/complete`, `/close` and `/reopen` are actions of their own (permissions `prod.orders:complete`, `prod.orders:close`, `prod.orders:reopen`; migration 0037 gives them to every role that could release orders); `complete` is refused (409 `steps_missing`) while a required recipe step is not done (docs/decisions/0011); only a draft is changed or deleted; every change of status goes into the history (who, when, comment);
- **M3b (done): the shop floor of the orders** (`POST /api/production-orders/<no>/{issue,issue/check,return,report}`, permission `prod.orders:report`):
  - issue: the materials go out lot by lot in the order of the product's pick policy (FEFO / FIFO / LIFO, `inventory/picking.py`, shared with the sales invoices); expired lots and blocked locations are never used; `issue/check` shows the lots first;
  - report: the quantity made goes in with its lot (typed, else the order's, else `MO<no>`), expiry (date + shelf life) and location (default location, else receiving), at the actual cost of the order so far; the co-products and by-products of the recipe go in with it, each with its cost share (docs/decisions/0010); backflushed materials go out with it; return: a quantity issued goes back into its lot at its cost;
  - every move is a stock movement PROD with the order number, checked first (nothing moves while one problem is left); the order keeps the lots used and made (its genealogy);
  - in progress → completed (reopen) → closed: the actual cost (materials issued + estimated operations for the quantity made) and the variance against the estimate of the whole order for the quantity made (main product and co-products, docs/decisions/0010) are kept on closing.
- **Traceability and recall (done, step 3 of the SCOR / ISO plan)**: **Production > Lots and traceability** (`GET /api/traceability?product=&lot=`, permission `prod.traceability:view`, read only):
  - origin, one step back: the reception (supplier, supplier lot, PO) and, for a lot made here, the lots each order used, down to the suppliers; uses, one step forward: the orders that used it and the lots they made;
  - recall: for the lot and every lot made from it, the customers (posted invoices less credit notes), the stock still on hand and the open orders; every stock movement of the lot;
  - `GET /api/traceability/export?product=&lot=&lang=` writes the same as an .xlsx (openpyxl: the Docker image must be built again).
- **Audit trail and security log (done, step 4 of the SCOR / ISO plan)**: **Administration > Audit log** (administrator; `GET /api/audit`, `/api/audit/filters`, `/api/audit/export`):
  - table `audit_log`, written in its own transaction and never changed: security events (sign-in ok / failed with the reason, account locked, refused while locked, unlocked, sign-out, password changed / refused, access refused) and every change made through the API (an after_request hook: POST / PUT / PATCH / DELETE answered with a success, with the screen and action of its permission, the record and the body sent; passwords masked; calculations and checks, whose permission is a view, are left out);
  - lockout: 5 failed sign-ins in a row lock the account for 15 minutes (`ERP_LOCKOUT_ATTEMPTS`, 0 = off, `ERP_LOCKOUT_MINUTES`); Administration > Users shows *Locked* and **Unlock** (`POST /api/users/<id>/unlock`).
- **Lot status and nonconformances (done, step 5 of the SCOR / ISO plan)**: a new **Quality** menu (permissions `qa.lots:view|change`, `qa.nc:view|create|edit|delete|close`):
  - **Quality > Lot status** (`GET /api/lot-status?status=&product=&q=`, `GET|POST /api/lot-status/<product>/<lot>` `{cStatus, cReason}`, `POST /api/lot-status/hold` `{lots, cReason}`): released, on hold, quarantine or rejected, with the reason and the history of every change (tables `lot_status`, `lot_status_history`; a lot without a row is released);
  - a lot that is not released is left out of the sales invoices and of the materials of the production orders (`inventory/picking.py`), and not counted as available; the error is `insufficient_released` when only held lots are left; it can still be moved, adjusted or counted;
  - **Quality > Nonconformances** (`/api/nonconformances`, `POST /<no>/close`, `/<no>/reopen`): what was found (source, document, product, lot, quantity, severity), *Hold the lot* puts the lot on hold when saved; closing needs the disposition and the corrective action, and sets the lot (use as is: released, scrap / return to supplier: rejected, rework: stays on hold);
  - **Production > Lots and traceability** shows the status of the lots and holds every released lot a recall reaches in one click.
- **Records of the recipe steps on the shop floor (done, step 6 of the SCOR / ISO plan, M4)**: the card **Recipe steps** of a released or in-progress order (`GET /api/production-orders/<no>/steps`, `POST /api/production-orders/<no>/steps/record` `{iOpSeq, iStep, cValue, cLot, cComment, cSecondUser, cSecondPassword}`, permission `prod.orders:report`; `powererp/modules/production/records.py`):
  - each record keeps who, when, the value, the limits of the step at that time and whether it is within them (table `production_orders_records`); records are never changed, a step is recorded again;
  - a value out of its limits needs the corrective action and is written in the history of the order; a critical step *block* refuses report and complete (`step_blocked`) until recorded again within its limits; *hold the lot* puts the lot made on hold in Quality > Lot status (also a lot reported later); *warn* stops nothing;
  - second signature: another user, checked with their password (`bad_signature`; audit events `signature_ok` / `signature_failed`); a required role is checked on the signer (an administrator always may); conditions (`TEMP_PATE < 24`) and frequencies (once, each lot, every N units, every N minutes).
- **Supply chain indicators (done, step 7 of the SCOR / ISO plan, ISO 9001 9.1)**: **Reports > Supply chain indicators** (`GET /api/kpi/scor?from=&to=&horizon=`, permission `rep.scor:view`, read only; `powererp/modules/reports/kpi.py`):
  - reliability (perfect orders: invoices without a credit note, production on time and yield, supplier fill rate, receptions without a nonconformance, shop floor steps right first time), responsiveness (production cycle time, time to close a nonconformance), cost (production cost variance, gross margin), assets (stock value, turns, days of supply, value of the lots held back and of the lots to expire);
  - the lots to watch (expiring within the horizon, held by quality), the stock by product (days of supply, slow movers), the nonconformances by source and severity and the deviations of the shop floor; migration 0032 gives the view to the roles that release production orders.
- **Personal data (done, item 9 of the SCOR / ISO plan, Quebec Law 25)**: **Administration > Personal data** (administrator; `powererp/modules/privacy`):
  - find a person (users, former users still named in the documents or the audit log, customer and ship-to contacts, warehouse managers, CRM prospects of the current company: `GET /api/privacy/search?q=`), their file (`GET /api/privacy/<kind>/<ref>`: what is kept, the documents that name the user, the audit events) and its export (`/export?format=json|xlsx`);
  - anonymize (`POST /api/privacy/<kind>/<ref>/anonymize`, cannot be undone; a user must be inactive): the user name becomes `anon-<id>` in every column listed in `USER_COLUMNS` (a test fails when a new table keeps a user name and is not listed), the e-mail and phone (unless another record still has them) and the name beside them are replaced in what the audit log kept, the IP addresses emptied; the documents stay;
  - the privacy policy (person in charge, hosting and region, retention in months: `GET|PUT /api/privacy/policy`) and the retention list (`GET /api/privacy/retention`, `POST /api/privacy/retention/apply`): inactive users with no activity and contacts of inactive customers with no invoice for that long. No migration.

## Sales

B2B sales, Quebec first (GST 5 % + QST 9.975 %), in CAD, built step by step, one PR each: V1 customers and company profile, V2 price lists and discounts, V3 invoices (draft), V4 posting (the stock goes out only then, after every check), V5 printing FR / EN, V6 credit notes. No receivables in this phase: the invoice is the end of the flow. Production orders made from sales come after M3.

- **V1 (done): Sales → Customers** (`/api/customers/<code>`): name and legal name, invoice language (FR / EN), billing address, e-mail, tax group (QC by default; EXO with an exemption number), payment terms, default discount %, shipping warehouse, notes; **ship-to addresses** (one default; an address can have its own tax group, since the taxes follow the place of delivery: ON for a delivery in Ontario) and **contacts** (those marked *Invoices* receive them). A tax group used by a customer or one of its addresses cannot be deleted.
- **V2 (done): Sales → Price lists** (`/api/price-lists/<code>`): prices by product, unit and quantity (one line per quantity break; empty unit = the sales unit), an optional discount % per line (0 = net price), discounts by product category (also on the subcategories), validity dates. A list is shared by several customers (HORECA, DIST) or belongs to one customer (its negotiated prices); each customer points to its price list (*Price list* field). The **Price check** tab of a customer shows what it pays and why: `GET /api/pricing?customer=&product=&qty=&uom=&date=`:
  1. price: the line of the customer's price list (active and valid that day) with the highest quantity reached, converted to the unit asked for; else the list price of the product (Price 1, per sales unit);
  2. discount: the line's; else the category's (or a parent category's) in the price list; else the customer's discount %;
  3. net price = price × (1 − discount); below the product's minimum price it is flagged (the invoice will refuse it).
  A price list used by a customer, a product in a price list and a category with a discount cannot be deleted.
- **V3 (done): Sales → Invoices** (`/api/sales-invoices/<no>`, drafts numbered 1, 2, 3...; the definitive invoice number comes with the posting in V4). Pick the customer: its default ship-to address, warehouse, language and payment terms are proposed. Then the lines, product and quantity: the screen asks the server to calculate the draft as you type (`POST /api/sales-invoices/calc`, nothing saved):
  1. each line takes the customer's price and discount (V2); a price or discount typed by hand is kept (source *manual*); net price = price × (1 − discount), refused below the product's minimum price; amount = quantity × net price, to the cent; the description is in the invoice language;
  2. the taxes follow the place of delivery: the tax group of the ship-to address, else the customer's (EXO: none); a zero-rated or exempt product (bread, PAIN-BL-675) keeps its own group on its line;
  3. the taxes are calculated on the total of the lines of each tax group, at the invoice date (e.g. QC: GST 5 % + QST 9.975 %; ON: HST 13 %), then subtotal, discounts given, taxes and total.
  The stock does not move with a draft. A customer or product used by an invoice cannot be deleted.
- **V4 (done): posting.** **Check** (`POST /api/sales-invoices/<no>/check`) lists what must be fixed (the same checks as the draft, then the stock) and the stock each line will take, without changing anything. **Post** (`POST /api/sales-invoices/<no>/post`) does it only when nothing is left to fix, in one transaction:
  1. each line of a stocked product goes out of the invoice's warehouse, in stock units, in the order of the product's **Stock out order** (Inventory tab of the product): FEFO (the lots expiring first), FIFO (the stock received first) or LIFO (the stock received last); *Automatic* = FEFO for a product with an expiry date, else FIFO. An expired lot is never sold. One OUT movement (document SO, the invoice number) per lot / location / serial number, kept on the invoice (*Stock taken out*) with its cost; a service does not move;
  2. the invoice gets its definitive number, without gaps, never below *Invoice numbers start at* (Administration → System settings → Company profile), and can no longer be changed or deleted.
- **V5 (done): printing.** **Print** on an invoice opens it as a page to print or save as PDF (`GET /api/sales-invoices/<no>/print?lang=fr|en`), in the invoice's language by default: the company (address, NEQ, GST / HST and QST numbers), bill-to and ship-to addresses, invoice number and date, terms and due date (*n30* = 30 days), customer PO, the lines with the lots / serial numbers that went out, the taxes with their registration numbers, the total in CAD and the company's note. A draft prints with *DRAFT* / *BROUILLON* and its draft number.
- **V6 (done): credit notes.** **Credit note** on a posted invoice makes a draft credit note (`POST /api/sales-invoices/<no>/credit`) with every line not credited yet; it is a sales invoice of type *credit* (`cType`, `cOrigInvoice`). Its header is the invoice's (customer, places, language, tax group: the taxes at the invoice's date). Each line credits a line of the invoice (`iOrigLine`), at its price and discount unless another one is typed, at most the quantity invoiced and not credited yet by posted credit notes. **Return** (`lReturn`): the goods come back to the stock when it is posted, into the lots / locations / serial numbers they went out of, at their cost (ADJ movements, document SO); unchecked, only the price is credited. Checked, posted (numbered NC-1, NC-2...) and printed (*Note de crédit* / *Credit note*) like an invoice.
- **Administration → System settings → Company profile** (`GET /api/company`, `PUT /api/admin/company` for administrators): the name, legal name, address, phone, e-mail, website, NEQ and the FR / EN note printed on the invoices. The GST / HST and QST numbers are not typed twice: they are the registration numbers of the active tax codes, returned with the profile.
- Demo: 5 customers (Montréal, Québec, Gatineau with a ship-to in Ottawa, an exempt daycare, an Ontario distributor invoiced in English), 3 price lists (HORECA, DIST valid 2026-2027, EPICERIE-QC for one customer) and 3 draft invoices ready to check and post (QC, Ontario HST, exempt); the maple products company has its own profile, 4 customers (retailers, hotels, a distributor), 3 price lists, 9 posted invoices, a credit note and 2 drafts (`data/sales.json`, `data/maple/sales.json` and `story.json`, `tools/make_maple_data.py`).

## Run

### Python

```bash
docker compose up -d db          # PostgreSQL on localhost:5433 (databases powererp and powererp_test)
pip install -r requirements.txt
python app.py
```

Without `DATABASE_URL`, the ERP uses `postgresql://powererp:powererp@127.0.0.1:5433/powererp` (the database of `docker compose up -d db`).

Open http://localhost:5050/ (change the port with the `PORT` environment variable).

The first start creates the administrator `admin` with the password in `ERP_ADMIN_PASSWORD`; without it a random password is written to `instance/initial-admin-password.txt` (never to the log): read it, sign in, change the password and delete the file. Then create the other users in **Administration → Users**.

### Docker

On a server, use **`docker/docker-compose.yml`** (PostgreSQL + ERP, settings in `docker/.env`, backups, several clients, HTTPS): see [`docker/README.md`](docker/README.md).

```bash
cd docker && cp .env.example .env && docker compose up -d --build     # http://localhost:5050/
```

For development, `docker-compose.yml` at the root runs PostgreSQL on port 5433 for the ERP and the tests (`docker compose up -d db`), or PostgreSQL + ERP (`docker compose up -d --build`).

Or the image alone, on an existing PostgreSQL (one database per client):

The images run gunicorn (`gunicorn.conf.py`; `WEB_CONCURRENCY`, `GUNICORN_THREADS`, `GUNICORN_TIMEOUT`; the master runs the migrations once, before the workers, so the timeout never cuts an upgrade) as the user
`powererp` (uid 10001): a backups folder mounted from a Linux host must be writable by it (`sudo chown 10001:10001 backups`).

```bash
docker build -t erp-sample .
docker run -d -p 5050:5050 -e DATABASE_URL=postgresql://user:password@dbhost:5432/powererp -e ERP_ADMIN_PASSWORD=change-me --name erp-sample erp-sample
```

The data lives in PostgreSQL (volume `pgdata` with docker compose). Several ERP processes (or containers) can use the same database: nothing is kept in memory between requests.

### Settings (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `DATABASE_URL` | `postgresql://powererp:powererp@127.0.0.1:5433/powererp` | PostgreSQL database (`postgres://`, `postgresql://` or `postgresql+psycopg://`) |
| `ERP_ADMIN_USER` / `ERP_ADMIN_PASSWORD` | `admin` / random (written to `instance/initial-admin-password.txt`, or `ERP_ADMIN_PASSWORD_FILE`) | Administrator created when the database has no user |
| `ERP_ADMIN_PASSWORD_FILE` | `instance/initial-admin-password.txt` | Where a generated first administrator password is written (mode 600; never to the log) |
| `ERP_TIMEZONE` | `America/Toronto` | Time zone of the business dates (today, posting dates, lot expiry, release / completion times), an IANA name; the server clock (UTC in a container) is not used for them (docs/decisions/0019) |
| `ERP_SECRET_KEY` | random, saved in the database | Signs the login cookie. Set it in production: a copy of the database (a backup) holds the stored key |
| `ERP_TRUSTED_PROXIES` | `0` | Number of reverse proxies (nginx) before the ERP: the client address of the audit log and of the login throttle is taken from `X-Forwarded-For` only then, and the scheme from `X-Forwarded-Proto` (over HTTPS the answers carry `Strict-Transport-Security`). Behind nginx set `1` |
| `ERP_LOGIN_IP_ATTEMPTS` / `ERP_LOGIN_IP_MINUTES` | `20` / `10` | Failed logins / second signatures from one address before it gets 429 for a while (`0`: off). docs/decisions/0014 |
| `ERP_COOKIE_SECURE` | off | `1` sends the login cookie over HTTPS only (set it behind HTTPS) |
| `ERP_MAIL_ALLOW_PRIVATE` | off | `1` lets a company's own mail server be inside the server's network, on any port. Only for a server whose single client is its owner; never on the online service: off, only public addresses and the ports 25, 465, 587, 2525 are accepted. docs/decisions/0051 |
| `ERP_LOCKOUT_ATTEMPTS` / `ERP_LOCKOUT_MINUTES` | `5` / `15` | Failed sign-ins in a row that lock an account, and for how long (`0` attempts: no lockout) |
| `ERP_API_KEY` | none | Header `X-API-Key`: required by the PowerERP web services (PowerWARE-compatible format, `/cgi-bin/...`; without a key they answer 401), and lets SkyAI and scripts call `/api/...` without a login, except the administrator routes (users, roles, backups, audit log, personal data, company profile, demo data: 403) |
| `ERP_AGENT_RATE_LIMIT` | `600` | Requests per minute per Agent Key (Administration > API keys); beyond it 429 `rate_limited` with `Retry-After` until the next minute (`0`: no limit). docs/decisions/0034 |
| `ERP_AGENT_LOG_DAYS` | `365` | Days the activity of the Agent Keys (every call: path, query, status, IP address) is kept; older rows are deleted at each start, at each read of an activity and every 1,000 calls (`0`: kept for good). One row per call (about 200 bytes plus indexes: a year of one call a second is some GB): use `90` for busy agents. It holds IP addresses: keep it short enough for Quebec's Law 25. docs/decisions/0034 |
| `ERP_POWERWARE_OPEN` | `0` | `1` opens the PowerERP web services (`/cgi-bin/...`) to anyone while `ERP_API_KEY` is empty (local development only; a warning is logged at start) |
| `ERP_MAX_CONTENT_LENGTH` | `10485760` (10 MB) | Largest request body, in bytes (larger: 413) |
| `ERP_RESEED` | off | A token (any text, e.g. `2026-11-29-a`; `0` is off): the next start loads the demo data over the data of the tables, once — the token is saved in the database and the same token never re-seeds again (a new token does). Without it, the demo data is loaded only into an empty database; a database holding data seeded from another dataset keeps it (warning in the log; a new `ERP_RESEED` token switches) |
| `ERP_DATASET` | full data when its files are in `data/`, else `data/demo/` | `demo` always seeds from `data/demo/` (fictitious data) |
| `WEB_CONCURRENCY` / `GUNICORN_THREADS` / `GUNICORN_TIMEOUT` | `2` / `4` / `120` | Docker images (gunicorn): worker processes, threads per worker, seconds before a silent worker is restarted. The automatic backups run in one worker only |
| `ERP_ENV` | empty | `development` allows `FLASK_DEBUG=1` in `python app.py` and, with `ERP_TENANCY=saas`, the mail folder `ERP_MAIL_FILE_DIR` (a demo without SMTP: nothing is sent); never in production |
| `HOST` / `PORT` | `127.0.0.1` / `5050` | Address and port of `python app.py` (the development server; the Docker images bind `0.0.0.0:5050` in `gunicorn.conf.py`) |
| `FLASK_DEBUG` | off | `1` turns on Flask's debugger in `python app.py`, **only** with `ERP_ENV=development` (ignored otherwise: the debugger runs code sent from the browser) |
| `ERP_SCENARIO` | `maple` | Demo scenario of the first start: `maple` (maple products company: syrup, butter, candy, fudge from barrels of three sugar bushes, with two months of history; data/maple built by tools/make_maple_data.py), `purchasing` (SkyAI, no production) or `manufacturing`. A data set chosen in System settings wins, then the scenario the database was seeded with (an upgrade keeps its data) |

## Backups

**Administration → Backups** (administrators): automatic backups on/off, every N hours (1–720), the folder
(on the ERP server; in Docker `/app/backups`, mounted on the host) and how many backups are kept (the oldest
`powererp-*.dump` files of the folder are deleted beyond it). "Back up now" makes one at once; the files can be
downloaded from the same screen. A backup is `pg_dump --format=custom` of the whole database (the Docker image
has pg_dump 16; elsewhere set `PG_DUMP` to the pg_dump command). Restore one into an empty database with:

```bash
pg_restore --clean --if-exists --no-owner -d <database> powererp-YYYYMMDD-HHMMSS.dump
```

When several ERP processes share the database, only one of them runs a scheduled backup (PostgreSQL advisory lock).

## Tests

```bash
docker compose up -d db
pip install -r requirements-dev.txt
python -m pytest
```

There are two kinds of tests:

- **API tests** (`tests/*.py`): the contract of the screens and of SkyAI. They empty the PostgreSQL test database (`TEST_DATABASE_URL`, default `powererp_test` on localhost:5433; its name must contain `test`), migrate it, start the ERP with the demo dataset and reset the data before each test. They cover login and users, GL accounts / cost centers / suppliers, purchase orders, receptions, invoices, the PowerWARE XML services read by SkyAI, `apCreatePO.p`, products / taxes / inventory, backups, the UI modules and the database save.
- **Unit tests** (`tests/unit/`): the business rules of each service on memory repositories, without Flask nor the database (a few seconds: `python -m pytest tests/unit`). Fixtures and stand-ins are in `tests/unit/conftest.py` and `tests/unit/helpers.py`.

`python -m pytest --cov=powererp` adds the coverage report (the CI prints it). Run the tests before every change to the ERP.

## Security and SkyAI

- The screens and `/api/...` need a login (session cookie `powererp_session`, 12 hours), or the header `X-API-Key: <ERP_API_KEY>`. The administrator routes (users, roles, backups, audit log, personal data, company profile, demo data reset / clear) need a logged-in administrator: the API key gets 403 there. `GET /api/health` is open (Docker healthcheck).
- **Agent Keys** (docs/decisions/0034): named keys for automated agents, created by a logged-in administrator in **Administration → API keys** (one per agent, optional last day, revocable). The full key (`perp_ak_` + 43 characters) is shown once; only its SHA-256 is stored. An agent sends `Authorization: Bearer <key>` and acts as the administrator `agent:<name>`: every `/api/...` route a logged-in administrator may call (users, roles, backups, audit log, personal data, demo data reset / clear included) and the PowerERP web services (`/cgi-bin/...`), with no CSRF check. It can never create, list, revoke or read the activity of the keys, save the backup settings or download a backup file (403 there; `ERP_API_KEY` gets 403 too), nor remove the last administrator who can sign in (an administrator without a password does not count). It can never set or change a password (403 `agent_no_password`): a user it creates has no password until an administrator sets one. The user names `system`, `api`, `agent` and `agent:*` are reserved. An unknown, revoked or expired key: 401 `invalid_key` (the same answer for the three); too many wrong keys from one address: 429 `too_many_attempts` for its wrong keys (a valid key is looked up first and never blocked by it) (the login throttle, `ERP_LOGIN_IP_ATTEMPTS` / `ERP_LOGIN_IP_MINUTES`, counted as `agent_key_failed` in the audit log); over `ERP_AGENT_RATE_LIMIT` calls a minute: 429 `rate_limited` with `Retry-After`. Every call is logged per key, reads included (method, path, query with secret-looking values as `***`, status, IP, duration, record; never a body), kept `ERP_AGENT_LOG_DAYS` days; the changes are also in the audit log under `agent:<name>`, and creating / revoking a key are audit events.
- A change (POST / PUT / PATCH / DELETE) sent with the session cookie needs the header `X-Requested-With: PowerERP` (the screens send it) or an `Origin` / `Referer` of the ERP's host, else 403 `csrf`. Calls with the API key or an Agent Key are not checked.
- The PowerERP web services (PowerWARE-compatible format, `/cgi-bin/...`, used by SkyAI) do not use the login: they need `ERP_API_KEY`, sent in the header `X-API-Key`. Without `ERP_API_KEY` they answer 401 (closed by default). Set `ERP_API_KEY` and, in SkyAI **Configuration → APIs**, set each PowerERP API's authentication to *API Key*, in the header `X-API-Key`. For local development only, `ERP_POWERWARE_OPEN=1` opens them without a key (a warning is logged at start).
- Request bodies are limited to `ERP_MAX_CONTENT_LENGTH` (10 MB by default).

## Connect SkyAI to PowerERP

In SkyAI, open **Configuration → APIs** and, in every SkyAI / PowerWARE API, replace the mock API host (`http://skyai-api:5002`) with PowerERP host. The rest of the URL stays the same:

| SkyAI API | URL |
|---|---|
| PO Details | `http://<erp-host>:5050/cgi-bin/cgiip.exe/WService=wsbroker1/wm/custom/vol100/SkyAI/getPODetails.p` |
| Unbilled PO | `.../SkyAI/getUnbilledPO.p` |
| Unbilled Receiving | `.../SkyAI/getUnbilledReceiving.p` |
| Receiving Details | `.../SkyAI/getReceivingDetails.p` |
| GL Accounts | `.../SkyAI/getGLaccounts.p` |
| Supplier Terms | `.../SkyAI/getSupplierTerm.p` |
| Invoice creation without PO | `.../SkyAI/apInvoiceNoPO.p` (POST) |
| Invoice creation with PO | `.../SkyAI/apInvoiceWithPO.p` (POST) |

`<erp-host>` depends on where SkyAI runs:

- SkyAI backend running in Docker, PowerERP running on the host machine: `host.docker.internal`.
- Both in Docker: add PowerERP to the same network as the backend and use the service name, e.g. in `docker/docker-compose.yml`:

  ```yaml
  erp-sample:
    build:
      context: ../PowerERP
    container_name: erp-sample
    ports:
      - "5050:5050"
    networks:
      - invoice-dev-network
  ```

  and use `http://erp-sample:5050`.

What happens when SkyAI creates an invoice:

- `apInvoiceNoPO.p` / `apInvoiceWithPO.p` create the invoice in the ERP, with its lines (GL / cost centers for invoices without PO, receptions for invoices with PO). It is listed in **Invoices** with the "SkyAI" badge, as *Draft* when SkyAI sends `lIncomplete=true`, otherwise *Posted*.
- The receptions billed by an invoice with PO leave `getUnbilledReceiving.p`.
- A second invoice with the same supplier and invoice number is rejected with `Facture existante`, like PowerWARE. The mock API's error simulation (`?simulate_error=1`, invoice numbers containing `FAIL` / `ERROR`) is not in the ERP: such numbers are real invoices. The database refuses a second invoice of the same supplier and number (unique index, migration 0036), so a SkyAI retry sent while the first call is still running also gets `Facture existante`.
- An invoice that fails half-way is rolled back before the `ttError` is answered (still HTTP 200 + `ttError`, the contract): nothing of it is kept. An unexpected error answers `Erreur lors de la création de la facture` (the details are in the server log, never in the answer); the business messages stay as they are.
- The `dsInput` XML is read with `defusedxml`: a document with a DTD, entities or external references is answered `XML invalide`. Control characters that XML 1.0 forbids are removed from the XML sent back.
- The audit log records these calls under the module **PowerERP web services** (`api`).
- To put everything back for the next demo, restart once with a new `ERP_RESEED` token.

## Project structure

Each business area is a module with the same layers. A module talks to another one only through a service
given by the container (or a registry), never through its tables:

```mermaid
flowchart LR
    UI["Screens<br/>static/js"] -->|JSON| API
    SkyAI["SkyAI<br/>PowerWARE-compatible XML"] --> INT["integrations/powerware"] --> SVC
    subgraph module["powererp/modules/&lt;area&gt;"]
        API["api<br/>Flask routes"] --> SVC["service<br/>business rules"] --> REPO["repository<br/>SQLAlchemy Core"]
    end
    REPO --> DB[("PostgreSQL<br/>Alembic migrations")]
    SVC -.->|"references, lookups, dashboard"| REG["registries<br/>(container)"]
```

```
app.py                  # entry point: app = create_app()
powererp/
  factory.py            # create_app(): database, modules, seed; services registered in the container
  container.py          # dependency container
  core/                 # AppError + error handler, value parsing, pagination, HTTP helpers
  modules/              # one package per business area: routes -> services -> repository
    system/             #   screens' files, dashboard, lookups, demo data life cycle (reset / clear)
    auth/ admin/ ledger/ suppliers/ taxes/ catalog/ purchasing/ inventory/ production/
  integrations/powerware/  # PowerERP web services (PowerWARE-compatible format) used by SkyAI (routes, XML, apCreatePO.p)
  models/ store.py stock.py settings.py database.py schemas.py seed/
migrations/             # Alembic schema migrations (applied when the ERP starts)
static/                 # UI, no build step: index.html, styles.css, i18n*.js (EN/FR)
  js/                   #   ES modules: main.js (entry), core, state, router, login, menu, lookups, views
    resources/          #   list / form definitions of each screen (erp.js, inventory.js)
    screens/            #   generic list and form, dashboard, replenishment, backups, account
data/                   # Seed data (JSON) for an empty database
tests/                  # API tests (the contract) and tests/unit (services, without Flask nor database)
```

## API documentation

The full reference of the API is built from the routes themselves (`powererp/apidocs`, decision 0036): every
operation with who may call it (session, Agent Key, `X-API-Key`), its parameters, request and response examples and
errors, the error codes, paging and the limits of calls. The PowerWARE-compatible services used by SkyAI have their own
section.

- **In the app:** the page `/#/api-docs` (for example `http://localhost:5050/#/api-docs`), with a search, copy
  buttons and a curl command per operation. It has **no menu entry**: type the address while signed in as an
  administrator (signed out, the sign-in comes first, then the page; another user lands on the dashboard).
- **OpenAPI 3.1:** `GET /api/admin/api-docs/openapi.json` (a signed-in administrator or an Agent Key), and the copy
  in `docs/api/openapi.json`.
- **Postman:** the collection is downloaded from the page (or written with `--postman-collection` below; it is not
  committed: about 1 MB, generated), the environment is `docs/api/powererp.postman_environment.json` (set
  `base_url`, then paste the `agent_key`, or the `api_key` for the PowerWARE folder).

A new route must be documented in `powererp/apidocs/areas/` (examples in `powererp/apidocs/examples/`): the tests fail
on a route without documentation, on documentation of a route that no longer exists, or on an error a module raises
that its operations do not list with that status. Then refresh the copies. The export needs no database: it never
connects, migrates nor seeds (`DATABASE_URL` is not read).

```
python -m powererp.apidocs export docs/api            # write openapi.json and the Postman environment
python -m powererp.apidocs export docs/api --check    # tell whether they are up to date
python -m powererp.apidocs export some/folder --postman-collection   # also write the Postman collection
```

## API

The short list below is a summary; the reference is the API documentation above. All endpoints return JSON. Lists accept `q` (search), `page`, `size`, `sort`, `dir` (`asc`/`desc`) and `f_<field>` filters.

| Resource | Endpoints |
|---|---|
| GL accounts | `GET/POST /api/gl-accounts`, `GET/PUT/DELETE /api/gl-accounts/<code>` |
| Cost centers | `GET/POST /api/cost-centers`, `GET/PUT/DELETE /api/cost-centers/<cc1>[/<cc2>]` |
| Suppliers | `GET/POST /api/suppliers`, `GET/PUT/DELETE /api/suppliers/<code>` |
| Purchase orders | `GET/POST /api/purchase-orders`, `GET/PUT/DELETE /api/purchase-orders/<po>` |
| Receptions | `GET/POST /api/receptions`, `GET/PUT/DELETE /api/receptions/<no>`, `POST /api/receptions/<no>/check`, `POST /api/receptions/<no>/post` |
| Invoices | `GET/POST /api/invoices`, `GET/PUT/DELETE /api/invoices/<id>` |
| Login | `POST /api/auth/login` `{username, password}`, `POST /api/auth/logout`, `GET /api/auth/me`, `POST /api/auth/password` `{current, password}` |
| Users (admin) | `GET/POST /api/users`, `GET/PUT/DELETE /api/users/<id>` |
| Agent Keys (a logged-in admin only) | `GET /api/admin/agent-keys?q=&status=&page=&size=`, `POST /api/admin/agent-keys` `{name, expiresAt?}` (answers the key once, in `key`), `POST /api/admin/agent-keys/<id>/revoke`, `GET /api/admin/agent-keys/<id>/activity?from=&to=&method=&status=&path=&page=&size=` |
| Tax codes / groups | `GET/POST /api/tax-codes`, `GET/PUT/DELETE /api/tax-codes/<code>`, same for `/api/tax-groups`; `GET /api/tax-groups/<code>/calc?amount=&date=` |
| Units / categories | `/api/uom`, `/api/categories` (same CRUD) |
| Products | `GET/POST /api/products`, `GET/PUT/DELETE /api/products/<code>` (the item includes its stock by warehouse) |
| Warehouses / locations | `/api/warehouses/<code>`, `/api/locations/<warehouse>/<code>` |
| Reorder parameters | `/api/stock-params/<product>/<warehouse>` |
| Stock movements | `GET/POST /api/stock-movements`, `GET /api/stock-movements/<no>` (no change or delete once posted) |
| Inventory | `GET /api/inventory/stock`, `GET /api/inventory/valuation`, `GET /api/inventory/replenishment`, `POST /api/inventory/replenishment/po` |
| Physical counts | `GET/POST /api/stock-counts`, `GET/PUT/DELETE /api/stock-counts/<no>`, `POST .../<no>/generate`, `POST .../<no>/post` |
| Customers | `GET/POST /api/customers`, `GET/PUT/DELETE /api/customers/<code>` |
| Price lists / pricing | `GET/POST /api/price-lists`, `GET/PUT/DELETE /api/price-lists/<code>`; `GET /api/pricing?customer=&product=&qty=&uom=&date=` |
| Sales invoices | `GET/POST /api/sales-invoices`, `GET/PUT/DELETE /api/sales-invoices/<no>`; `POST /api/sales-invoices/calc` and `/<no>/calc` (calculated, not saved); `POST /api/sales-invoices/<no>/check`, `/<no>/post`; `GET /api/sales-invoices/<no>/print?lang=` (HTML); `POST /api/sales-invoices/<no>/credit` (a credit note of it) |
| Company profile | `GET /api/company`, `PUT /api/admin/company` (administrators) |
| Other | `GET /api/health`, `GET /api/summary`, `GET /api/lookups/<kind>` (the view of a screen that uses that list, `LOOKUP_SCREENS` in `powererp/core/permissions.py`; administrators and the API key: every list) `<suppliers\|gl\|cc\|po\|terms\|buyers\|taxcodes\|taxgroups\|uom\|categories\|products\|stockproducts\|warehouses\|locations\|customers\|customer_terms\|price_lists\|sellable_products>?q=` |

Errors come back as `{"error": "required" | "duplicate" | "numeric" | "not_found", "field": "..."}`.
