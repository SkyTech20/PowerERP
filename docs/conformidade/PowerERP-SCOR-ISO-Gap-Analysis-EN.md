# PowerERP: gap analysis against SCOR and the ISO standards

Version 2, 2026-12-03. Based on the code of the SkyTech20/PowerERP repository up to PR #83.
Version 1 (2026-11-25) covered the code up to PR #47.

Legend: ✅ meets · 🟡 partly meets · ❌ missing · ⏳ planned

---

## 1. Summary

- **SCOR is not a certification.** It is the ASCM (formerly APICS) reference model that splits the supply chain into standard processes and defines metrics for each one. An ERP "follows SCOR" when it covers those processes and can calculate the metrics. There is no seal.
- **No ISO standard certifies an ERP.** ISO certifies the **company** (ISO 9001, ISO 27001, ISO 22000). Software can be **assessed** against ISO/IEC 25010 (software product quality) and can **support** a customer getting certified. The accurate statement is: "PowerERP is built in line with SCOR and ISO/IEC 25010 and supports the requirements of ISO 9001, ISO 22000/HACCP, the SFCR and Quebec's Law 25".
- **What changed since version 1** (PRs #54 to #62, 25 and 26 November; and #76 to #83, 30 November to 3 December): steps 1 to 7 and 9 of the plan are done.
  - **Purchasing:** a reception puts the stock in with the supplier's lot. The supplier invoice pulls the PO and the reception, with a 3-way match and the purchase price variance.
  - **Production:** production orders consume lots and record the genealogy and the actual cost. The shop floor records the recipe steps, the deviations and the corrective actions.
  - **Quality and traceability:** a lot can be traced and recalled. Lots have a status, with nonconformances.
  - **Security:** there is an audit trail, with a lockout after failed logins.
  - **Reporting:** a SCOR KPI dashboard.
  - **Privacy:** the Law 25 package.
- **What is still missing:** sales orders with shipping (and the perfect order metrics that depend on them), allergens, supplier rating, hardening (MFA, encrypted off-site backup, restore test, dependency scanning), MRP, RMA, calibration and CAPA.

| Reference | Version 1 (PR #47) | Today (PR #83) | After steps 8, 10, 11 and 12 |
|---|---|---|---|
| SCOR (processes) | 🟡 about 45% | 🟡 about 70% | ✅ about 85% |
| SCOR (metrics) | ❌ | 🟡 cost, assets and part of reliability | ✅ |
| ISO/IEC 25010 | 🟡 good base | 🟡 / ✅ | ✅ |
| ISO/IEC 27001 (support) | 🟡 | 🟡 / ✅ | ✅ |
| ISO 9001 (support) | 🟡 | 🟡 / ✅ | ✅ |
| ISO 22000 / HACCP / SFCR | 🟡 base ready, execution missing | ✅ only allergens missing | ✅ |
| Quebec Law 25 | ❌ / 🟡 | ✅ | ✅ |

The percentages are an estimate of coverage, not an official measure.

---

## 2. SCOR (Supply Chain Operations Reference)

Classic SCOR (version 12) has 6 processes: **Plan, Source, Make, Deliver, Return, Enable**. The current version, the **SCOR Digital Standard (SCOR DS)**, renamed and regrouped them into 7: **Orchestrate, Plan, Order, Source, Transform, Fulfill, Return**. The table uses the classic names, with the new name in brackets.

### 2.1 Processes

| Process | What PowerERP has | What is missing | Status |
|---|---|---|---|
| **Plan** (Plan) | Replenishment by reorder point / maximum, making one purchase order per supplier; work calendars; capacity of work centers and resources; setup matrix; availability and shortage of each material on the production order | Demand forecast, master production schedule (MPS), MRP (requirements exploded through the recipes), S&OP, capacity planning (CRP), scheduling | 🟡 |
| **Source** (Source) | Suppliers and supplier items; purchase orders; receptions that **put the stock in** with lot, supplier lot, expiry and location (PR #54); supplier invoices pulled from the PO and the reception, with a 3-way match, taxes by product group and the stock cost adjusted by the price variance (PRs #76 to #80); GL account, cost center and project from the product; SkyAI integration | Receiving inspection, supplier rating (on time, quality), approved supplier per item | 🟡 / ✅ |
| **Make** (Transform) | Complete production master data; **production orders** (M3a, PR #55) from the approved recipe; shop floor (M3b, PR #56): material issue by lot in FEFO order, backflush, report of the lot made, give back, genealogy and actual cost with variance; **recipe steps recorded** on the shop floor (M4, PR #60) with limits, deviation, corrective action, second signature and required role; co-products and by-products; guided shop floor screen (PR #83) | Scheduling, OEE, scrap by reason, time reporting per operation | ✅ |
| **Deliver** (Order + Fulfill) | Customers with ship-to addresses, price lists and discounts, invoices with taxes by place of delivery, stock out on posting (FEFO / FIFO / LIFO; an expired or unreleased lot is never sold), FR/EN printing | **Sales order** with a promised date, reservation / ATP (available to promise), picking and shipping (packing slip, bill of lading), accounts receivable | 🟡 |
| **Return** (Return) | Credit note with return to stock into the same lot / location / serial number, at the original cost; lot status (released, on hold, quarantine, rejected) and nonconformances (PR #59) | Return authorization (RMA), return reason, return to supplier | 🟡 |
| **Enable** (Orchestrate) | Master data, taxes with rate history, role-based access control with history, **audit trail and security log** (PR #58), **KPI dashboard** (PR #61), automatic backups, FR/EN in-app help, demo scenarios | Business rules configurable per customer, supply chain risk management | ✅ |

### 2.2 SCOR level 1 metrics

SCOR measures 5 performance attributes (SCOR DS added sustainability and resilience). Since PR #61, **Reports > Supply chain indicators** shows the figures of a period grouped by those attributes.

| Attribute | Main metric | What the dashboard shows now | What is missing |
|---|---|---|---|
| Reliability | Perfect Order Fulfillment (complete, on time, without error) | Credit notes, nonconformances by source and severity, shop floor deviations | Sales order with promised date and actual delivery date |
| Responsiveness | Order Fulfillment Cycle Time | Dates of invoices, receptions and production orders | Sales order date and shipping date |
| Agility | Upside / downside flexibility | Capacity of work centers and resources | Production plan (MPS) |
| Cost | Total supply chain management cost, cost of goods sold (COGS) | Cost of stock out movements, actual cost of production orders with variance, purchase price variance | Posting to the GL |
| Asset management | Cash-to-cash cycle time, inventory turns, days of supply | Days of supply by product, slow movers, lots expiring and on hold | Receivables for cash-to-cash |

---

## 3. ISO/IEC 25010:2023 (software product quality)

This is the standard that assesses **the software itself**. The 2023 version has 9 characteristics.

| Characteristic | What PowerERP has | What is missing | Status |
|---|---|---|---|
| Functional suitability | The modules enforce their rules (no negative stock, lot / expiry required, minimum price, invoice numbers without gaps, an unreleased lot never goes out, a critical step blocks the report) | Sales orders, receivables, MRP | 🟡 |
| Performance efficiency | PostgreSQL, one transaction per request, paging, documented lock order | No load test and no response-time target | 🟡 |
| Compatibility | REST API, PowerWARE-format web services for SkyAI, .xlsx exports (traceability, audit log, personal data), Docker, several instances on one database | Standard CSV import / export, EDI | 🟡 |
| Interaction capability (formerly usability) | Consistent screens, FR/EN, F1 help per screen and per field, errors shown on the field, screens without access hidden, a step-by-step shop floor that confirms before stock goes out (PR #83) | Tests with real users, verified accessibility (WCAG), tablet use on the shop floor | 🟡 / ✅ |
| Reliability | Atomic transactions, stock movements never changed, Alembic migrations, automatic backups with rotation, health check (`/api/health`) used by Docker | Regular restore test, backup copy off the server, alerts | 🟡 |
| Security | Login required, hashed passwords with a minimum policy, lockout after 5 failed logins, throttling per IP address, sessions revoked on password change, roles with permissions per screen and action, audit trail, secure cookie over HTTPS, API key | MFA, encryption of the database and backups at rest | 🟡 / ✅ |
| Maintainability | Modular code by domain, about 1150 API tests and 100 UI tests, GitHub CI with coverage, black / ruff / mypy, code review before merge, one pull request per step, decisions recorded in `docs/decisions/` | | ✅ |
| Flexibility (formerly portability) | Docker, settings by environment variables, configurable business time zone, company_id on every table, demo scenarios | Multi-company on screen, other currencies on sales | 🟡 |
| Safety | Critical steps block the report or hold the lot when a value is out of limits; a lot on hold is never used nor sold | | ✅ |

---

## 4. ISO/IEC 27001:2022 (information security)

ISO 27001 certifies the **organization that runs the system** (SkyTech as supplier and host, or the customer). The software is not certified, but it must provide the Annex A controls that depend on it.

| Annex A control | In PowerERP | Status |
|---|---|---|
| 5.15 / 5.18 Access control and access rights | Configurable roles, permissions per screen and action, administration screens for ADMIN only | ✅ |
| 8.2 Privileged access rights | Separate ADMIN; history of role changes; admin actions in the audit trail | 🟡 access review report missing |
| 8.5 Secure authentication | Hashed passwords with a minimum policy, lockout after failed logins, throttling per IP, session revocation, signed session cookie, HTTPS | 🟡 MFA missing |
| 8.13 Information backup | Automatic backups with rotation and download | 🟡 encryption, off-site copy and restore test missing |
| 8.15 / 8.16 Logging and monitoring | Append-only audit trail (PR #58): successful and failed logins, lockouts, password changes, refused access and every change made through the API; Administration > Audit log with filters and export | 🟡 automatic alerts missing |
| 8.24 Use of cryptography | HTTPS behind the proxy | 🟡 encryption of the database / backups at rest missing |
| 8.25 to 8.29 Secure development and testing | Code review on every pull request, CI, automated tests | 🟡 dependency scanning (pip-audit / Dependabot) missing |
| 8.32 Change management | One pull request per step, versioned migrations, approval before merge | ✅ |

The organizational part (security policy, risk assessment, contracts, training) is outside the software and belongs to SkyTech or the customer.

---

## 5. ISO 9001:2015 (quality of the customer's company)

The ERP supports the requirements that need records and control.

| Requirement | In PowerERP | Status |
|---|---|---|
| 7.5 Documented information (document control) | Recipes with versions, approval (draft → in review → approved → obsolete), comparison and history | ✅ |
| 8.4 Control of external providers | Suppliers and supplier items; 3-way match on the invoice | ❌ supplier rating and approved supplier per item missing |
| 8.5.1 Control of production | Steps with limits recorded on the shop floor, critical steps, second signature, required role; an order cannot be completed without its required steps | ✅ |
| 8.5.2 Identification and traceability | Lot, serial number, expiry, movements never changed, genealogy of production orders, trace backward and forward (PR #57) | ✅ |
| 8.7 Nonconforming outputs | Lot status (released, on hold, quarantine, rejected) and nonconformance record with disposition and corrective action (PR #59) | ✅ |
| 7.1.5 Monitoring and measuring resources (calibration) | Resources | ❌ instrument calibration missing |
| 7.2 Competence | | ⏳ P11 operators and skills |
| 9.1 Monitoring and measurement | SCOR KPI dashboard (PR #61) | ✅ |
| 10.2 Corrective action | Corrective action on step deviations and nonconformances | 🟡 customer complaints and CAPA missing |

---

## 6. ISO 22000 / HACCP and the SFCR (food, Canada)

For food customers, such as the maple products company of the demo scenario. The **SFCR** (Safe Food for Canadians Regulations, enforced by the CFIA) requires traceability "one step back and one step forward": where each lot came from and where it went, with records kept for **2 years** and given to the CFIA on request in an electronic format that opens in a spreadsheet. It also requires a preventive control plan (PCP), which includes HACCP.

| Requirement | In PowerERP | Status |
|---|---|---|
| Lot and expiry of products | Lot / serial / expiry control on the product, required on movements | ✅ |
| Stock out by expiry | Automatic FEFO; an expired or unreleased lot is never sold nor used | ✅ |
| One step forward (who I sold to) | Production > Lots and traceability: customers (invoices less credit notes), stock and open orders of a lot and of everything made from it | ✅ |
| One step back (who I bought from) | The reception records the supplier's lot and puts the stock in; the trace shows the reception, the supplier and the PO | ✅ |
| Internal genealogy (input lots → produced lot) | Production orders keep the lots used and the lots made | ✅ |
| Critical control points, limits and monitoring | Critical steps with target, limits, frequency (once, per lot, every N units or minutes) and action (block, hold the lot, warn), recorded with who, when and the limits at that time | ✅ |
| Corrective actions and verification | A deviation requires the corrective action; second signature with another user's password; nonconformances | ✅ |
| Allergens | | ❌ allergen field on the product, inherited through the recipe and printed, missing |
| Recall (mock and real) | Trace of a lot with .xlsx export in seconds, and every released lot of the recall put on hold in one click | ✅ |
| Records kept for 2 years | Movements and records never deleted; backups | 🟡 explicit retention rule for production records missing |

---

## 7. Quebec Law 25 (protection of personal information)

Not an ISO standard, but **mandatory** for anyone handling personal information in Quebec. Even in B2B the ERP keeps personal information: names, e-mails and phone numbers of customer and supplier contacts, and the users' data (employees). The Law 25 package came with PR #62 (Administration > Personal data, administrator only).

| Requirement | In PowerERP | Status |
|---|---|---|
| Person in charge of the protection of personal information | Recorded in the ERP's privacy policy; the appointment is the customer's | ✅ |
| Confidentiality by default and least access | Roles, hidden screens, personal data for the administrator only | ✅ |
| Register of confidentiality incidents | Organizational; the audit trail helps the investigation | 🟡 |
| Privacy impact assessment before data leaves Quebec | The hosting region is recorded in the privacy policy. Only the demo environment exists today; production will be hosted in Canada | 🟡 choose the region at go-live (ideally ca-central-1, Montreal) and record it in the privacy policy |
| Retention and destruction | Retention period in months; list of inactive users and contacts with no activity, anonymized one by one or all at once | ✅ |
| Right of access and data portability (since Sept. 2024) | A person's file exported to Excel or JSON | ✅ |
| Reasonable security | See section 4 | 🟡 / ✅ |

Related: the **Charter of the French Language (Bill 96)** asks for software and business documents to be available in French. PowerERP has its screens, help, descriptions, invoices and exports in French. ✅

---

## 8. Next steps (by priority)

| # | Step | Covers | Size | Status |
|---|---|---|---|---|
| 1 | Receptions move the stock with the supplier's lot, expiry and location | SCOR Source, SFCR, ISO 9001 8.5.2 | Small | ✅ PR #54 |
| 2 | Production orders (M3) consuming lots and producing a lot, which builds the genealogy | SCOR Make, SFCR, HACCP, ISO 9001 | Large | ✅ PRs #55 and #56 |
| 3 | Traceability and recall report, exported to a spreadsheet | SFCR, ISO 22000 | Medium | ✅ PR #57 |
| 4 | Audit trail and security log, lockout after failed attempts | ISO 27001 8.15 / 8.5, ISO 25010, Law 25, ISO 9001 | Medium | ✅ PR #58 |
| 5 | Lot status and nonconformance record | ISO 9001 8.7, HACCP, SCOR Return | Medium | ✅ PR #59 |
| 6 | Shop floor (M4) recording critical steps, deviations and corrective actions | HACCP, ISO 22000, ISO 9001 8.5.1 | Large | ✅ PR #60 (guided screen in PR #83) |
| 7 | SCOR KPI dashboard | SCOR metrics, ISO 9001 9.1 | Medium | ✅ PR #61 |
| 8 | **Sales order** with promised date, reservation and shipping | SCOR Deliver, reliability and responsiveness metrics | Large | ❌ |
| 9 | Law 25 package | Law 25 | Small | ✅ PR #62 |
| 10 | **Hardening**: optional MFA, encrypted off-site backup, restore test, dependency scanning, access review report | ISO 27001, ISO 25010 reliability | Medium | ❌ |
| 11 | **Allergens** on the product, inherited through the recipe and printed | SFCR, ISO 22000 | Small | ❌ |
| 12 | **Supplier rating** (on time, quality) and approved supplier per item | ISO 9001 8.4, SCOR Source | Medium | ❌ |
| 13 | Later: MRP / master schedule and demand forecast; RMA; calibration; complaints and CAPA; retention of production records | SCOR Plan and Return, ISO 9001 | Large | ❌ |

**Suggested order:** 11 (allergens) → 8 (sales order) → 12 → 10 → 13.

- Step 11 is small and closes the last SFCR gap for a food customer.
- Step 8 is the largest, and it enables the perfect order and cycle time metrics.
- Step 10 matters most once a customer runs in production on SkyTech hosting.

SFCR traceability can be demonstrated today with the maple products demo scenario:

1. A reception with the supplier's lot.
2. A production order.
3. The lot traced backward and forward.
4. The spreadsheet export.
5. The recall hold.

**Question for Mohamed:** which standard do your customers ask for most (for example a CFIA audit, an FSSC 22000 / SQF certification of a food customer, or ISO 9001 at a metal shop)? That decides whether step 8, 10 or 12 comes first.
