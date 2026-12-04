# PowerERP — A factory from scratch with three warehouses: test script

A script to test the whole ERP **starting from nothing**, like a new customer: company setup (with the logo), chart of accounts and cost centers, taxes, units, three warehouses with aisles, racks and levels, suppliers, products, recipes, purchasing, receptions, two-stage production, quality, sales, a credit note and traceability back to the supplier.

The factory is **Les Aliments Nordiques inc.**, in Lévis (QC). It buys frozen strawberries, sugar, pectin and packaging, cooks a **strawberry puree** (the semi-finished product) and uses it for **two finished products**: strawberry jam in a 250 ml jar and strawberry fruit jellies in a 200 g pouch.

| Warehouse | For | Locations (zone-aisle-rack-level) |
|---|---|---|
| **MP** | Raw materials and packaging | R-A-01-1 to R-B-03-3 (2 aisles × 3 racks × 3 levels = 18) + QUAI (receiving) |
| **INT** | Semi-finished goods (puree) | T-A-01 to T-A-04 (4 tanks) |
| **PF** | Finished goods | F-A-01-1 to F-B-04-2 (2 aisles × 4 racks × 2 levels = 16) + EXPED (shipping) |

Screen labels are in English, as the ERP shows them with the **EN** button. The expected values were checked in the ERP on 2026-11-30, after PRs #67 to #70. **Always use today's date** (the field comes with it): the ERP refuses to post production on a future date. This is why expiry dates are given as "today + N days".

**Before you start:** log in as an administrator. The company logo is ready in [assets/aliments-nordiques-logo.png](../assets/aliments-nordiques-logo.png) (transparent PNG, 1200 × 400; the SVG source is next to it). Download the file to your computer.

---

## 0. Start from scratch

| Step | Expected |
|---|---|
| **Administration > System settings**, card *Data*, **Clear all data** and confirm | "All data cleared." Users, roles and settings are kept. |
| **Inventory > Products**, **Suppliers**, **GL Accounts / Cost Centers** | Empty lists. |
| **Inventory > Categories / units** | The **standard units are kept** (they are the same for every company): CM, DZ, G, H, KG, KM, L, LB, M, MG, MIN, ML, MM, UN, with the standard conversions (1 KG = 1000 G, 1 DZ = 12 UN…). No categories. |

> Production order, nonconformance and credit note numbers carry on from where they were (they are never reused, not even after clearing). Write down the number the ERP gives and use it in the next steps. Invoices start at the number set on the company (5001); if this script was run before, they carry on after the last one (5003, 5004…).

## 1. The company and the logo

**Administration > System settings**, card *Company*

| Field | Value |
|---|---|
| *Name* | Aliments Nordiques |
| *Legal name* | Les Aliments Nordiques inc. |
| Address | 2400, boulevard de la Rive-Sud, Lévis, QC, G6W 6N9, CA |
| *Phone* / *E-mail* / *Website* | 418 555-0700 / factures@aliments-nordiques.ca / www.aliments-nordiques.ca |
| *Quebec enterprise number (NEQ)* | 1170000099 |
| *Invoice numbers start at* | 5001 |
| *Invoice note (French)* | Merci de votre confiance ! Paiement par virement : voir les coordonnées au verso. |
| *Invoice note (English)* | Thank you for your business! Payment by bank transfer: see the details overleaf. |

| Step | Expected |
|---|---|
| **Save** | "Company profile saved." |
| *Logo* shows "No logo". **Choose an image…** and pick a .pdf or .txt file | Refused: "This file is not an image the ERP can read (use PNG, JPEG, GIF or WebP)." |
| Pick an image over 5 MB | Refused: "The image is too big (5 MB at most)." |
| Pick the file `aliments-nordiques-logo.png` | "Logo saved." The preview shows; the button becomes **Change the logo…** and **Remove the logo** appears. A large image is made smaller (it fits 600 × 240) and turned upright like the photo. |
| Reload the page (F5) | The logo is still there. |
| **Remove the logo**, confirm, then pick it again | It goes ("No logo") and comes back. Keep the logo for the rest of the script. |
| The card's **?** icon | The help says where the logo is printed (invoices, credit notes and the traceability Excel file). |

## 2. Chart of accounts (GL accounts)

**General Ledger > GL Accounts / Cost Centers**, tab *GL accounts*, **New** for each account. Leave *Type* empty: the ERP suggests it from the first digit.

| Account | Description (French) | Description (English) | Requires a cost center |
|---|---|---|---|
| 1100 | Banque | Bank | |
| 1310 | Stock - matières premières | Inventory - raw materials | |
| 1320 | Stock - produits semi-finis | Inventory - semi-finished goods | |
| 1330 | Stock - produits finis | Inventory - finished goods | |
| 2100 | Comptes fournisseurs | Accounts payable | |
| 2310 | TPS à recevoir | GST receivable | |
| 2320 | TVQ à recevoir | QST receivable | |
| 2330 | TPS à payer | GST payable | |
| 2340 | TVQ à payer | QST payable | |
| 4100 | Ventes - confitures | Sales - jams | |
| 4200 | Ventes - confiseries | Sales - confectionery | |
| 5100 | Achats - matières premières | Purchases - raw materials | |
| 5110 | Achats - emballages | Purchases - packaging | |
| 5200 | Coût des produits vendus | Cost of goods sold | |
| 5700 | Entretien et réparations | Maintenance and repairs | ✔ |

| Step | Expected |
|---|---|
| List | 15 accounts with a coloured type: 1xxx *Asset*, 2xxx *Liability*, 4xxx *Revenue*, 5xxx *Expense*. Filters *Type* and *Active*. |
| **EN**/**FR** button | The description changes language. |
| Open 5700 | *Requires a cost center* ticked. |
| Create 1100 again | Refused: the code already exists. |

## 3. Cost centers (department and sub-department)

The GL account and the cost center are **independent**: neither sits inside the other. They only meet on the line of a purchase (supplier invoice or reception): the account says **what** (e.g. 5700 maintenance), the cost center says **who** spent it (e.g. 200-210 cooking).

Tab *Cost centers*:

| Department (CC1) | Sub-department (CC2) | Description (French) | Description (English) |
|---|---|---|---|
| 100 | | Administration | Administration |
| 200 | | Production | Production |
| 200 | 210 | Cuisson (purée) | Cooking (puree) |
| 200 | 220 | Remplissage et emballage | Filling and packing |
| 300 | | Entrepôts | Warehouses |
| 400 | | Ventes | Sales |
| 500 | | Qualité | Quality |

| Step | Expected |
|---|---|
| For 210 and 220: open 200 and use **＋ Sub-department** | A new form with *Department* 200 already filled. |
| List | A tree: 200 Production and, under it, ↳ 210 and ↳ 220. |
| Create 600 / 610 (a sub-department without its department) | "Create the department (CC1 alone) first, then its sub-departments." |
| Delete 200 | Refused: it has sub-departments. |

## 4. Taxes

**Administration > Taxes**

| Step | Value / expected |
|---|---|
| *Tax code* TPS | *Description (French)* Taxe sur les produits et services, *Description (English)* Goods and Services Tax, *Kind* GST, jurisdiction CA, number 701234567 RT0001, GL collected 2330, GL recoverable 2310, 100 % recoverable, rate 5 % from 2008-01-01. |
| *Tax code* TVQ | *Description (French)* Taxe de vente du Québec, *Description (English)* Quebec Sales Tax, *Kind* PST, jurisdiction QC, number 1201234567 TQ0001, GL 2340 / 2320, rate 9.975 % from 2013-01-01. |
| *Tax group* QC | Québec - TPS + TVQ, *Treatment* Taxable, lines TPS and TVQ (no tax on tax). |
| *Tax group* ZERO | Détaxé (aliments de base), *Treatment* Zero-rated, no lines. |
| Calculate $100.00 with group QC | TPS 5.00 + TVQ 9.98 = $114.98. |
| **Administration > System settings**, *Tax registration numbers* | The TPS and TVQ numbers show (they are printed on the invoice). |

On the printed invoice, the tax line shows the description, the code and the rate: "Taxe sur les produits et services (TPS) 5 %". With "TPS" as the description, it prints "TPS (TPS) 5 %".

## 5. Units and categories

**Inventory > Categories / units**

| Step | Value |
|---|---|
| Units | Nothing to create: KG (Kilogram), G (Gram) and UN (Unit) are already there after **Clear all data**. Check they are active. |
| Conversion | 1 KG = 1000 G is already there. Creating KG → G again: refused as a duplicate. |
| Categories | RAW Matières premières / Raw materials; PACK Emballages / Packaging; WIP Produits semi-finis / Semi-finished products; FG Produits finis / Finished products. |

## 6. Warehouses and locations (aisle, rack, level)

**Inventory > Warehouses / locations**, **New** for each warehouse (factory address, *Type* Warehouse, *Uses locations* ticked):

| Code | Name (French) | Name (English) |
|---|---|---|
| MP | Entrepôt des matières premières | Raw materials warehouse |
| INT | Entrepôt des produits semi-finis | Semi-finished goods warehouse |
| PF | Entrepôt des produits finis | Finished goods warehouse |

| Step | Expected |
|---|---|
| Open MP | Two tabs: *Warehouse* and *Locations*. The *Locations* tab says "No location yet…". |
| Tab *Locations*, card *Generate locations*: *Zone* R, *Aisle* A to B, *Rack* 01 to 03, *Level* 1 to 3, *Type* Reserve, **Preview** | "18 location(s) will be created.": R-A-01-1, R-A-01-2 … R-B-03-3. Nothing is saved yet. |
| **Create** | 18 locations in the tab's list, in picking order (10, 20, 30…). |
| **Create** again with the same values | None new: the 18 show as already existing and skipped. |
| *Aisle* A to Z, *Rack* 01 to 99, *Level* 1 to 9 | Refused: "Too many locations at once (2000 at most): make smaller ranges." |
| *Rack* 03 to 01 | Refused: "Invalid range: … the first one not after the last." |
| **New location** (in the tab): QUAI, "Quai de réception", *Type* Receiving, *Several products* ticked, *Zone*, *Aisle*, *Rack* and *Level* empty | Back on MP's *Locations* tab with QUAI in the list. **Back** from a location always returns to its warehouse. |
| MP's *Warehouse* tab: open the *Receiving location* list | Only QUAI shows: the list has only locations of type *Receiving*, active and not blocked. |
| *Receiving location* QUAI, **Save** | Saved; back to the warehouse list. |
| Open QUAI and change its *Type* to Reserve, **Save** | Refused: "This location is the receiving or shipping location of its warehouse: it keeps its type…". Cancel. |
| INT: *Zone* T, *Aisle* A, *Rack* 01 to 04, no *Level*, *Type* Picking | 4 locations: T-A-01 to T-A-04. *Receiving location* stays **empty** (INT has no location of type Receiving; production always gives the tank). |
| PF: *Zone* F, *Aisle* A to B, *Rack* 01 to 04, *Level* 1 to 2, *Type* Reserve | 16 locations: F-A-01-1 to F-B-04-2. |
| PF: **New location** EXPED, "Quai d'expédition", *Type* Shipping, no zone/aisle/rack/level | *Shipping location* EXPED (the list shows only EXPED). *Receiving location* stays **empty**: the racks are Reserve and production gives the rack. |
| If INT or PF already had a rack/tank as *Receiving location* (older version of this script) | The warehouse **Save** refuses: "This location is not of the right type…". Clear the field and save. |
| A warehouse with more than 10 locations | The search box shows: typing "B-02" filters the list. |

## 7. Suppliers

**Accounts Payable > Suppliers**, all in QC, CA, *Payment term* n30 (net 30 jours):

| Code | Name | Address | TPS number | TVQ number |
|---|---|---|---|---|
| FERME-ORLEANS | Ferme de l'île d'Orléans | 1830, chemin Royal, Saint-Laurent-de-l'Île-d'Orléans, G0A 3Z0 | 811111111RT0001 | 1211111111TQ0001 |
| SUCRES-LAUR | Sucres Laurentiens inc. | 500, rue des Raffineurs, Montréal, H1B 2C3 | 822222222RT0001 | 1222222222TQ0001 |
| EMBAL-QC | Emballages Québec ltée | 75, rue Industrielle, Saint-Hyacinthe, J2R 1C4 | 833333333RT0001 | 1233333333TQ0001 |

## 8. Products

**Inventory > Products > + New**. Enter **one product at a time**, going through the tabs from left to right; each table below is one tab. Only fill in what is in the tables; leave the rest as it comes. Save at the end (**Save**) and go to the next product.

Watch the defaults that must be changed: units in UN (the KG products need KG in all three), tax groups QC, *Can be sold* and *Can be purchased* ticked, *Stock out order* Automatic.

**1. General**

*Status* Active, *Product or service* Product, *Stock type* Physical (they come like this).

| Code | Category | Class | Description (FR) | Description (EN) |
|---|---|---|---|---|
| FRAISE-IQF | RAW | Raw material | Fraises surgelées IQF | Frozen IQF strawberries |
| SUCRE | RAW | Raw material | Sucre granulé | Granulated sugar |
| PECTINE | RAW | Raw material | Pectine de pomme | Apple pectin |
| POT-250 | PACK | Raw material | Pot en verre 250 ml | Glass jar 250 ml |
| COUV-63 | PACK | Raw material | Couvercle 63 mm | Lid 63 mm |
| ETIQ-CONF | PACK | Raw material | Étiquette confiture | Jam label |
| SACHET-200 | PACK | Raw material | Sachet refermable 200 g | Resealable pouch 200 g |
| PUREE-FRAISE | WIP | Kit / assembly | Purée de fraises cuite | Cooked strawberry puree |
| CONF-FRAISE-250 | FG | Finished product | Confiture de fraises, pot 250 ml | Strawberry jam, 250 ml jar |
| PATE-FRUIT-200 | FG | Finished product | Pâtes de fruits aux fraises, sachet 200 g | Strawberry fruit jellies, 200 g pouch |

**2. Units and dimensions**

No conversions on the product (the general ones from section 5 are enough). Weight and dimensions blank.

| Code | Stock unit | Purchase unit | Sales unit |
|---|---|---|---|
| FRAISE-IQF | KG | KG | KG |
| SUCRE | KG | KG | KG |
| PECTINE | KG | KG | KG |
| POT-250 | UN | UN | UN |
| COUV-63 | UN | UN | UN |
| ETIQ-CONF | UN | UN | UN |
| SACHET-200 | UN | UN | UN |
| PUREE-FRAISE | KG | KG | KG |
| CONF-FRAISE-250 | UN | UN | UN |
| PATE-FRUIT-200 | UN | UN | UN |

**3. Costs and prices**

*Costing method* Moving average, *Currency* CAD (they come like this). *Standard cost* = supplier price; *Price 1 (list)* only on the finished products.

| Code | Standard cost | Price 1 (list) |
|---|---|---|
| FRAISE-IQF | 4.20 | — |
| SUCRE | 1.10 | — |
| PECTINE | 18.00 | — |
| POT-250 | 0.38 | — |
| COUV-63 | 0.09 | — |
| ETIQ-CONF | 0.04 | — |
| SACHET-200 | 0.12 | — |
| PUREE-FRAISE | — | — |
| CONF-FRAISE-250 | — | 4.25 |
| PATE-FRUIT-200 | — | 5.50 |

**4. Taxes and accounting**

The accounts are picked from the chart of accounts list (section 2). *Cost center* blank.

| Code | Sales tax group | Purchase tax group | GL - sales | GL - purchases / expenses | GL - inventory | GL - cost of sales |
|---|---|---|---|---|---|---|
| FRAISE-IQF | ZERO | ZERO | — | 5100 | 1310 | — |
| SUCRE | ZERO | ZERO | — | 5100 | 1310 | — |
| PECTINE | ZERO | ZERO | — | 5100 | 1310 | — |
| POT-250 | QC | QC | — | 5110 | 1310 | — |
| COUV-63 | QC | QC | — | 5110 | 1310 | — |
| ETIQ-CONF | QC | QC | — | 5110 | 1310 | — |
| SACHET-200 | QC | QC | — | 5110 | 1310 | — |
| PUREE-FRAISE | ZERO | ZERO | — | — | 1320 | — |
| CONF-FRAISE-250 | ZERO | ZERO | 4100 | — | 1330 | 5200 |
| PATE-FRUIT-200 | QC | QC | 4200 | — | 1330 | 5200 |

**5. Inventory**

*Stocked* ticked (it comes ticked). *ABC class* and *Serial numbers* unchanged.

| Code | Default warehouse | Shelf life (days) | Lot numbers | Expiry date | Stock out order |
|---|---|---|---|---|---|
| FRAISE-IQF | MP | 365 | yes | yes | FEFO |
| SUCRE | MP | 730 | yes | yes | FEFO |
| PECTINE | MP | 730 | yes | yes | FEFO |
| POT-250 | MP | 0 | no | no | Automatic |
| COUV-63 | MP | 0 | no | no | Automatic |
| ETIQ-CONF | MP | 0 | no | no | Automatic |
| SACHET-200 | MP | 0 | no | no | Automatic |
| PUREE-FRAISE | INT | 30 | yes | yes | FEFO |
| CONF-FRAISE-250 | PF | 540 | yes | yes | FEFO |
| PATE-FRUIT-200 | PF | 365 | yes | yes | FEFO |

**6. Sales and logistics**

*PO required* stays as it comes; the rest blank.

| Code | Can be sold | Can be purchased |
|---|---|---|
| FRAISE-IQF | no | yes |
| SUCRE | no | yes |
| PECTINE | no | yes |
| POT-250 | no | yes |
| COUV-63 | no | yes |
| ETIQ-CONF | no | yes |
| SACHET-200 | no | yes |
| PUREE-FRAISE | no | no |
| CONF-FRAISE-250 | yes | no |
| PATE-FRUIT-200 | yes | no |

**7. Suppliers**

One line, only on the raw materials: *Currency* CAD, *Lead time (days)* 5, *Preferred* ticked. PUREE-FRAISE and the finished products have no supplier.

| Code | Supplier code | Price |
|---|---|---|
| FRAISE-IQF | FERME-ORLEANS | 4.20 |
| SUCRE | SUCRES-LAUR | 1.10 |
| PECTINE | SUCRES-LAUR | 18.00 |
| POT-250 | EMBAL-QC | 0.38 |
| COUV-63 | EMBAL-QC | 0.09 |
| ETIQ-CONF | EMBAL-QC | 0.04 |
| SACHET-200 | EMBAL-QC | 0.12 |

**8. Stock**: view only (empty until the first reception).

**9. Manufacturing**: only for PUREE-FRAISE, CONF-FRAISE-250 and PATE-FRUIT-200, **after saving** the product (**Save** goes back to the list: open the product again). Click **+ Add the manufacturing data**: *Make or buy* = Make, *Traceability* = By lot, **Save** (goes to *Production > Manufactured items*). With the product opened again, the tab shows Make and By lot. On the raw materials the tab stays without data (they are not made).

| Step | Expected |
|---|---|
| List | 10 products. |
| On a product, *GL - inventory* 9999 | Only existing accounts are accepted (the chart of accounts list). |
| **Production > Manufactured items** | The 3 manufactured products, *Make or buy* Make, lot tracing. |

## 9. Shop floor and recipes

**Production > Calendars**: USINE-1X5, "Usine : 1 équipe, lundi au vendredi", Monday to Friday, shift JOUR 07:00–15:30, 30 min break.

**Production > Work centers > + New**, in the screen order. *Type* Machines, *Calendar* USINE-1X5; *Finite capacity*, *Efficiency %* 100, *Utilization %* 100, *Queue time* and *Move time* 0 stay as they come. *Staging location*, *Output location* and *Notes* stay empty.

| Code | Description (French) | Description (English) | Setup rate / h | Run rate / h | Overhead rate / h | Cost center | Warehouse |
|---|---|---|---|---|---|---|---|
| CUISSON | Marmites de cuisson | Cooking kettles | 40 | 40 | 15 | 200-210 | INT |
| REMPLISSAGE | Ligne de remplissage | Filling line | 35 | 35 | 15 | 200-220 | PF |

**Production > Standard operations > + New**, in the screen order. On all of them: *Subcontracted* unticked, *Capability* empty, *Time given in* **min / lot** (it comes as *min / unit*: change it), *Reporting point* ticked, *Instruction* empty.

| Code | Description (French) | Description (English) | Work center | Run time | Setup (min) | Crew |
|---|---|---|---|---|---|---|
| CUIRE | Cuire la purée | Cook the puree | CUISSON | 90 | 20 | 1 |
| REMPLIR | Remplir et capsuler les pots | Fill and cap the jars | REMPLISSAGE | 60 | 15 | 2 |
| MOULER | Couler, sécher et ensacher | Pour, dry and bag | REMPLISSAGE | 120 | 15 | 2 |

**Production > Manufactured items**: the 3 manufactured products were already done in the *Manufacturing* tab (section 8).

**Production > Recipes > + New**: one recipe at a time, going through the tabs from left to right. In each table, do only the rows of the recipe you are entering. After **Save** the recipe stays open: **Submit for review**, then **Approve**.

**1. General**: *Revision* A, *Process type* **Batch** (it comes as *Discrete*: change it), *Reason for this version* "Première version", *Yield %* 100. *Description*, *Valid from/until*, *Minimum/Maximum batch* empty, *Issue lot-controlled materials before reporting* unticked.

| Product | Base quantity | Unit | Notes |
|---|---|---|---|
| PUREE-FRAISE | 100 | KG | 100 kg de purée : 105 kg de fraises (5 % d'évaporation). |
| CONF-FRAISE-250 | 100 | UN | 100 pots de 250 ml. |
| PATE-FRUIT-200 | 100 | UN | 100 sachets de 200 g. |

**2. Operations**: **+ Add line**, only *Op.* and *Operation*; leave the rest empty and **Save** copies it from the standard operation (work center, setup, *min / lot*, run time, crew).

| Product | Op. | Operation |
|---|---|---|
| PUREE-FRAISE | 10 | CUIRE |
| CONF-FRAISE-250 | 10 | REMPLIR |
| PATE-FRUIT-200 | 10 | MOULER |

**3. Materials**: **+ Add line** for each component. All on *Op.* 10, *Scrap %* empty, *Fixed* unticked. *Warehouse* empty: the production order takes each material from the material's own default warehouse (MP; the puree from INT). Fill it only when the material comes from another warehouse.

| Product | Seq. | Component | Quantity | Unit | Issue |
|---|---|---|---|---|---|
| PUREE-FRAISE | 10 | FRAISE-IQF | 105 | KG | Manual |
| CONF-FRAISE-250 | 10 | PUREE-FRAISE | 15 | KG | Manual |
| | 20 | SUCRE | 12 | KG | Manual |
| | 30 | PECTINE | **300** | **G** | Manual |
| | 40 | POT-250 | 100 | UN | Backflush |
| | 50 | COUV-63 | 100 | UN | Backflush |
| | 60 | ETIQ-CONF | 100 | UN | Backflush |
| PATE-FRUIT-200 | 10 | PUREE-FRAISE | 10 | KG | Manual |
| | 20 | SUCRE | 11 | KG | Manual |
| | 30 | PECTINE | **600** | **G** | Manual |
| | 40 | SACHET-200 | 100 | UN | Backflush |

**4. Steps**: **+ Add step**, *Operation* 10. *Instruction*, *Attachment*, *Condition* empty, *Second signature* unticked. PATE-FRUIT-200 has no steps.

| Product | Step | Step kind | Title (French) | Title (English) | What to fill in for the kind |
|---|---|---|---|---|---|
| PUREE-FRAISE | 10 | Add material | Verser les fraises (lire le lot) | Pour the strawberries (scan the lot) | *Material* 10 (FRAISE-IQF) |
| | 20 | Measure | Température de cuisson (85 °C ou plus) | Cooking temperature (85 °C or more) | *Value code* TEMP_CUISSON, *Value type* Number, *Required*, *Unit* °C, *Min* 85, *Target* 90, *Max* 98, **Critical**, *If out of limits* **Hold the lot**; *Frequency* Each lot |
| CONF-FRAISE-250 | 10 | Measure | Brix de la confiture (61 à 65) | Jam Brix (61 to 65) | *Value code* BRIX, Number, *Required*, *Unit* °Bx, *Min* 61, *Target* 63, *Max* 65, **Critical**, *If out of limits* **Block**; *Frequency* Once |
| | 20 | Check | Pots bien scellés | Jars well sealed | *Required*, **Critical**, *If out of limits* **Block**; *Frequency* Once |

**5. Co-products and by-products**: none.

| Step | Expected |
|---|---|
| PECTINE in G while the stock is in KG | Accepted thanks to the conversion 1 KG = 1000 G (it becomes 0.3 KG on the order). |
| Cost of the PUREE-FRAISE recipe (100 KG) | Materials $441.00 (105 × 4.20), operations $95.83, total $536.83 = 5.3683 / KG. |
| Recipe list | All three *Approved*. |

## 10. Purchasing and receptions

**Purchasing > Purchase orders** (today's date):

| PO | Supplier | Lines | Subtotal | TPS / TVQ | Total |
|---|---|---|---|---|---|
| PO-1001 | FERME-ORLEANS | FRAISE-IQF 400 KG × 4.20 | $1,680.00 | 0 / 0 (group ZERO) | $1,680.00 |
| PO-1002 | SUCRES-LAUR | SUCRE 500 KG × 1.10; PECTINE 10 KG × 18.00 | $730.00 | 0 / 0 (group ZERO) | $730.00 |
| PO-1003 | EMBAL-QC | POT-250 1200 × 0.38; COUV-63 1200 × 0.09; ETIQ-CONF 1200 × 0.04; SACHET-200 600 × 0.12 | $684.00 | 34.20 / 68.23 (group QC) | $786.43 |

The taxes come from each product's *Purchase tax group* (decision 0023): strawberries, sugar and pectin are in ZERO, the packaging in QC. Reception 700001 has no TPS/TVQ either (total $1,680.00).

**Purchasing > Receptions** (today's date, *Warehouse* MP). On each line type the *Location* and the *Supplier lot*; leave *Lot* (Automatic), *Expiry*, *GL*, *CC1* and *CC2* empty: the ERP proposes the lot and expiry on **Check**.

| Reception | PO | Lines (location, supplier lot) |
|---|---|---|
| 700001 | PO-1001 | FRAISE-IQF 200 KG in R-A-01-1 (IO-2611-A) and another 200 KG in R-A-01-2 (IO-2611-B) |
| 700002 | PO-1002 | SUCRE 500 KG in R-A-02-1 (SL-88231); PECTINE 10 KG in R-A-02-2 (PC-5512) |
| 700003 | PO-1003 | POT-250 in R-B-01-1, COUV-63 in R-B-01-2, ETIQ-CONF in R-B-01-3, SACHET-200 in R-B-02-1 |

| Step | Expected |
|---|---|
| Reception line: *CC1* 999 | "Unknown or inactive cost center on a line". The field only lists active centers; *CC2* only lists those of the department picked. Then leave it empty. |
| **Check** of 700001 | No problem: lots 700001-1 and 700001-2, expiry today + 365 days, $4.20/KG. |
| On **each** reception: **Save**, then **Check**, then **Put in stock** | **Save** only saves (the reception shows *Not in stock yet*). The stock only comes in with **Put in stock**; without it the production order has no materials. |
| **Inventory > Stock on hand** | Each lot in its location: FRAISE-IQF 200 in R-A-01-1 and 200 in R-A-01-2, SUCRE 500, PECTINE 10, jars, lids and labels 1200, pouches 600. |
| **Inventory > Products**, FRAISE-IQF | Average cost **$4.20** (two lines of the same product in the same reception keep the average). |
| **Inventory > Inventory valuation** | $3,094.00 (1,680 + 730 + 684). |

**Accounts Payable > Invoices > + New**: each supplier's invoice, which arrives after the goods. It closes the PO → reception → invoice cycle (it is what the supplier will be paid). *Invoice date* today, *Currency* CAD, *Status* Approved. One line per product, with *Item*, *Qty* and *Unit cost* as on the reception, *GL* the product's purchase account (section 8), CC1/CC2 empty and *Reception* the reception number. *TPS* and *TVQ* typed as on the reception.

| Supplier code | Invoice number | PO number | Lines (Item, Qty × Unit cost, GL) | Reception | TPS / TVQ | Invoice total |
|---|---|---|---|---|---|---|
| FERME-ORLEANS | FO-88412 | PO-1001 | FRAISE-IQF 400 × 4.20, 5100 | 700001 | 0 / 0 | $1,680.00 |
| SUCRES-LAUR | SL-20931 | PO-1002 | SUCRE 500 × 1.10, 5100; PECTINE 10 × 18.00, 5100 | 700002 | 0 / 0 | $730.00 |
| EMBAL-QC | EQ-5577 | PO-1003 | POT-250 1200 × 0.38; COUV-63 1200 × 0.09; ETIQ-CONF 1200 × 0.04; SACHET-200 600 × 0.12; all 5110 | 700003 | 34.20 / 68.23 | $786.43 |

| Step | Expected |
|---|---|
| Compare each invoice with its reception | Same quantities, prices and total ($1,680.00 / $730.00 / $786.43). |
| **Accounts Payable > Invoices** | The 3 invoices, *Approved*. The invoice does not change the stock or the average cost (that came from the reception). |

## 11. Supplier invoice: account and cost center

The goal is to test the rule from section 2: an account with *Requires a cost center* (5700) is only accepted on a line that has the cost center (CC1, and CC2 for the sub-department). It is an expense without a product: the repair of a piece of equipment.

**Accounts Payable > Invoices > + New**:

| Field | Value |
|---|---|
| *Supplier code* | SUCRES-LAUR |
| *Invoice number* | F-2611-01 |
| *Invoice date*, *Status*, *Currency* | as they come (today, Draft, CAD) |
| *PO number* | empty |
| Line: *Item* | empty (not a product) |
| *Description* | Réparation brûleur |
| *Qty* / *Unit cost* | 1 / 250.00 |
| *GL* | 5700 — Maintenance and repairs |
| *CC1* / *CC2* / *Reception* | empty for now |
| *Freight*, *TPS*, *TVQ* | 0 |

| Step | Expected |
|---|---|
| **Save** with *CC1* empty | Refused: "This GL account requires a cost center on the line (1: 5700)": line 1, account 5700. |
| Pick *CC1* 200 and open the *CC2* list | It shows only 210 and 220 (the sub-departments of 200). |
| *CC1* 200, *CC2* 210, **Save** | Saved; back to the invoice list. |
| **General Ledger > GL Accounts / Cost Centers**, *Cost centers* tab: deactivate 500 (*Active* unticked); open the invoice and the line's *CC1* list | 500 is not listed any more. Activate 500 again afterwards. |

## 12. Making the puree (INT) and the temperature deviation

**Production > Production orders > + New**: PUREE-FRAISE 100 KG, *Warehouse* INT, *Start* and *Due* today (always use today's date).

| Step | Expected |
|---|---|
| Card *Materials* | FRAISE-IQF 105 KG from MP. Estimated cost $536.83 (5.3683 / KG). |
| **Save**, **Release** | The order opens on its **Shop floor** tab: progress bar *1 Materials*, *2 Recipe steps*, *3 Production 0 / 100 KG*, *4 Complete*. |
| Card *1*, **Issue what is left** | The window shows 105 KG of lot 700001-1 (R-A-01-1). |
| **Confirm the issue** | Materials issued; the card is one line "✓ All materials issued". |
| Step 10 (pour) and step 20 temperature **92** | Within the limits. |
| Card *3 Report the production*: INT has no receiving location: when PUREE-FRAISE has no default location there either, the lot / expiry / location / date fields are open with the warning "No default or receiving location in this warehouse…"; **Report** with no location marks *Location* in red. Then *Quantity made* 100, *Location* T-A-01, **Report** | Lot MO&lt;n&gt; (e.g. MO16), expiry today + 30 days, cost 5.3683 / KG. |
| Card *3* after the report | The card is one line "✓ 100 KG made" with **Report more ▸**; a click opens the form again, *Quantity made* empty. |
| Card *4 Complete*: **Complete the order**, then **Close** | Actual cost $536.83 (tab *Lots & cost*): materials 441.00 + operations 95.83. |
| A second identical order; temperature **81** without a comment | "The value is out of its limits: write the corrective action". |
| Temperature **81** with the comment "Brûleur 2 en panne"; **Report** 98 KG in T-A-02 | The step stays in deviation and the new lot goes **on hold automatically**. Lots used: 95 KG of 700001-1 and 10 KG of 700001-2 (FEFO). |
| Card *4 Complete* | No button: "Before completing: … critical steps out of their limits". **Complete** (button on top) is refused: "Required steps of the recipe are not done yet" (10/20 Cooking temperature). The order stays *In progress* until quality decides (section 13 and the end of 14). |
| **Quality > Lot status** | The second order's lot *On hold*, reason "Order &lt;n&gt;, step 10/20 Cooking temperature (85 °C or more): 81 °C". |

## 13. Quality: nonconformance

**Quality > Nonconformances**, **New**:

| Field | Value |
|---|---|
| *Source* / *Ref* | Production / the second order's lot |
| *Product* / *Lot* / *Qty* | PUREE-FRAISE / MO&lt;n&gt; / 98 KG |
| *Severity* | Major |
| *Description* | Température de cuisson 81 °C (minimum 85 °C). |
| *Cause* | Brûleur 2 en panne. |
| *Disposition* | Rework |
| *Action* | Brûleur réparé; purée recuite à 90 °C; vérification du brûleur ajoutée à l'entretien hebdomadaire. |

| Step | Expected |
|---|---|
| **Save** | An open NC, with its number. The lot stays *On hold* until the puree is cooked again (end of section 14). |

## 14. Finished products (PF)

| Order | Steps | Expected |
|---|---|---|
| CONF-FRAISE-250 100 UN, *Warehouse* PF | Materials | PUREE-FRAISE 15 KG from INT, SUCRE 12 KG, PECTINE 0.3 KG, jars, lids and labels 100 UN. Estimated cost $208.87. |
| | **Issue what is left** (Shop floor tab) | The window shows the puree from the **good** lot (the first order's, in T-A-01). The held lot is never used. |
| | **Confirm the issue**; Brix 60 without a comment | "The value is out of its limits: write the corrective action". With the comment "Trop liquide" it is saved, but **Report** refuses: "A critical step is out of its limits: record it again within its limits first". |
| | Brix 63; *Pots bien scellés* = Yes; **Report** 100 in F-A-01-1 | Lot MO&lt;n&gt;, expiry today + 540 days. Jars, lids and labels go out by themselves (*backflush*). |
| | **Complete the order**, **Close** | Actual $208.87: materials 150.12 + operations 58.75 = 2.0887 / UN. |
| PATE-FRUIT-200 100 UN, PF | **Report** 100 in F-B-01-1 | Expiry today + 365 days. Actual $197.33: materials 88.58 + operations 108.75 = 1.9733 / UN. |
| Back on the second puree order (cooked again) | Step 20: temperature **90** with the comment "Purée recuite après réparation du brûleur" | Step *done*. The lot stays *On hold*: only quality releases it. |
| | **Complete**, **Close** | Actual cost $534.91 = 5.4583 / KG (98 KG made). |
| **Quality > Lot status**, the second order's lot | *Released* with the reason "NC &lt;n&gt; : purée recuite à 90 °C, conforme." | History: Released → On hold → Released. |
| **Quality > Nonconformances**, **Close** the NC | | *Closed*, *Disposition* Rework. |
| **Inventory > Stock on hand** | | PF: jam 100 in F-A-01-1, fruit jellies 100 in F-B-01-1. INT: the first order's puree 75 KG (100 − 15 − 10) and the second one's, released, 98 KG. MP: FRAISE-IQF 190 KG (lot 700001-2), SUCRE 477, PECTINE 9.1, jars/lids/labels 1100, pouches 500. |

## 15. Customers and price list

**Sales > Price lists > + New**, tab by tab:

**1. General**: *Code* **GROCERS**, *Description (French)* **Épiceries**, *Description (English)* **Grocers**. *Valid from* and *Valid to* empty (always valid), *Active* ticked, *Notes* empty.

**2. Prices**: **+ Add line** for each line. *Unit* empty (the product's sales unit, UN) and *Discount %* empty. Two lines for the jam: the price drops to 3.75 from 48 jars.

| Product | From qty | Unit price |
|---|---|---|
| CONF-FRAISE-250 | 1 | 3.95 |
| CONF-FRAISE-250 | 48 | 3.75 |
| PATE-FRUIT-200 | 1 | 4.95 |

**3. Discounts by category**: no lines. **Save**.

Customers with this list (*Price list* GROCERS on the customer) pay these prices; the others pay the product's *Price 1 (list)* (4.25 and 5.50).

**Sales > Customers > + New**, tab by tab (one customer at a time):

**1. General**, in the screen order. *Active* ticked; *Address line 2*, *Phone*, *Tax exemption no.*, *Payment term*, *Term description*, *Discount %* and *Notes* empty.

| Field | EPICERIE-BEAUCE | CAFE-VIEUX-QC |
|---|---|---|
| *Code* | EPICERIE-BEAUCE | CAFE-VIEUX-QC |
| *Name* | Épicerie de la Beauce | Café du Vieux-Québec |
| *Legal name* | Épicerie de la Beauce inc. | (empty) |
| *Invoice language* | French | English |
| *Address line 1* | 120, avenue du Palais | 35, rue Saint-Louis |
| *City* / *Province / State* / *Country* / *Postal code* | Saint-Joseph-de-Beauce / QC / CA / G0S 2V0 | Québec / QC / CA / G1R 3Z2 |
| *E-mail* | comptes@epicerie-beauce.ca | admin@cafevieuxqc.ca |
| *Tax group* | QC | QC |
| *Price list* | GROCERS | (empty: pays the product's *Price 1*) |
| *Shipping warehouse* | **PF** | **PF** |

**2. Ship-to addresses** and **3. Contacts**: no lines (the invoice goes to the customer's *E-mail*). **Save**.

## 16. Sales, printing with the logo and a credit note

**Sales > Invoices > + New**, one invoice at a time.

**1. General**, in screen order. *Date* today (already filled); *Customer PO*, *Ship to*, *Payment term*, *Term description* and *Notes* empty. *Tax group*, *Shipping warehouse* and *Invoice language* come from the customer.

| Field | Invoice 1 | Invoice 2 |
|---|---|---|
| *Customer* | EPICERIE-BEAUCE | CAFE-VIEUX-QC |
| *Tax group* (read only) | QC | QC |
| *Shipping warehouse* | PF | PF |
| *Invoice language* | French | English |

**2. Lines**: **+ Add line** for each product. Only *Product* and *Quantity*: *Description*, *Unit* (UN), *Unit price*, *Tax* and the accounts come from the product and the price list. *Discount %* empty.

| Invoice | Product | Quantity | Unit price | Amount | Tax |
|---|---|---|---|---|---|
| 1 EPICERIE-BEAUCE | CONF-FRAISE-250 | 48 | 3.75 (GROCERS list, 48 break) | 180.00 | ZERO |
| | PATE-FRUIT-200 | 24 | 4.95 (GROCERS list) | 118.80 | QC |
| 2 CAFE-VIEUX-QC | CONF-FRAISE-250 | 12 | 4.25 (product *Price 1*) | 51.00 | ZERO |
| | PATE-FRUIT-200 | 6 | 5.50 (product *Price 1*) | 33.00 | QC |

Jam is a basic grocery (ZERO): no TPS/TVQ. Fruit jellies pay TPS 5 % and TVQ 9.975 %.

**3. The *Totals* card** and the buttons, in order:

| Step | Invoice 1 (EPICERIE-BEAUCE) | Invoice 2 (CAFE-VIEUX-QC) |
|---|---|---|
| *Totals* | Subtotal 298.80, TPS 5.94, TVQ 11.85, **Total $316.59** | Subtotal 84.00, TPS 1.65, TVQ 3.29, **Total $88.94** |
| **Save** | The invoice stays open as a draft; **Print**, **Check** and **Post** appear. | Same. |
| **Check** | *Stock to take out* card: "Ready to post: nothing to fix."; jam from the lot in F-A-01-1, jellies from the lot in F-B-01-1. | Same, from the same lots. |
| **Post** (confirm) | Number **5001** (or the next one, see section 0). *Cost of goods sold* $147.62 (48 × 2.0887 + 24 × 1.9733). The invoice is locked. | Number **5002**. |
| **Print** | The logo in the corner, next to the company name; French text; TPS and TVQ numbers; the French invoice note (section 1). | In English, with the logo and the English note. |

**Credit note**: open 5001 and click **Credit note** (confirm). A draft credit note opens with every line of the invoice.

| Step | Expected |
|---|---|
| Delete the jellies line; on the jam, *Quantity* **2** and *Return* unchecked (broken jars: they don't come back to stock) | *Invoice credited* 5001. *Totals*: $7.50, no tax. |
| **Save**, **Post** | Number NC-&lt;n&gt;. No stock comes back. |
| **Print** | "Note de crédit" in French, with the logo. |

**Inventory > Stock on hand**, PF warehouse: jam 40 (100 − 48 − 12), jellies 70 (100 − 24 − 6).

## 17. Traceability back to the supplier (with the logo in Excel)

**Production > Lots and traceability**

| Step | Expected |
|---|---|
| FRAISE-IQF, lot 700001-1 | *Origin*: reception 700001, PO-1001, FERME-ORLEANS, supplier lot IO-2611-A. Movements: in 200, out 105 and 95 to the two puree orders. |
| *Uses* / *Customers* | Both puree lots, the jam and the jellies, and the customers EPICERIE-BEAUCE and CAFE-VIEUX-QC (recall). |
| The jam lot | Goes back to the good puree, then to strawberry lot 700001-1 and the supplier. |
| **Export** (Excel) | The *Summary* sheet opens with the **logo** at the top, above the summary. |
| *Uses* of the second puree order's lot | Not used yet: it was released after the jam and the jellies were made. |

## 18. Screen help

| Step | Expected |
|---|---|
| **?** on *System settings* | A *Logo* item. |
| **?** on *Warehouses / locations* | The *Locations* tab, the search, the generator (*Zone*, *Aisle*, *Rack*, *Level*, *Bin*, from/to, preview). |
| **?** on *GL Accounts / Cost Centers* | Explains *Type*, *Requires a cost center*, department and sub-department, and that the account and the cost center only meet on purchase lines. |
| **FR** button | The same help in French. |
