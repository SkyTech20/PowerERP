# 0007 - A reception in another currency than the company's goes into the stock only with its exchange rate

- **Status:** Accepted
- **Date:** 2026-11-29
- **Decided by:** user (rule), powererp-developer (fields and API)

## Context
A reception has a currency (`Devise`, PowerWARE field). Putting it into the stock (`ReceptionStockService`,
`POST /api/receptions/<no>/check` and `/post`) took its unit prices as if they were CAD, with only a warning
(`currency_not_cad`): a reception in USD gave a wrong average cost (`dAvgCost`), a wrong last cost (`dLastCost`) and
a wrong stock value. The ERP did not know the company's own currency either.

## Decision
- The company has a currency: `cCurrency` of the company profile (Administration > System settings; column
  `company_profile.currency`, migration 0035), an ISO code of 3 letters, **CAD** by default (and for a profile that
  has none). It is the currency of the costs and of the stock values.
- A reception has an exchange rate: `dTauxChange` (column `receptions.exchange_rate`, migration 0035; field of the
  reception form), the company currency for 1 unit of the reception's currency (1 USD = 1.365 CAD -> `1.365`).
  Empty = none; a rate of 0 or below is refused (`positive`). A payload without the field keeps the rate saved.
- A reception whose `Devise` is the company currency posts as before (rate 1), whatever that currency is (a company
  in USD posts its USD receptions normally; then a CAD reception is the foreign one).
- A reception in another currency **cannot be posted** without a rate: the check lists the problem
  `exchange_rate_required` (field `dTauxChange`, detail the currency) and the post answers 400 with it.
- With a rate, every unit price is converted (`PrixUnitaire x dTauxChange`, 4 decimals half up): the IN movements,
  the average cost and the last cost are in the company currency. The check shows the warning `currency_converted`
  and, per entry, `dUnitCost` (company currency) next to `dPrice` (the reception's price).
- The reception keeps its own amounts (`PrixUnitaire`, `MontantTotal`, `Devise`) in its currency: the PowerWARE /
  SkyAI records do not change; `dTauxChange` is a new field of the detail record.

## Rejected alternatives
- Keeping the warning only: the stock value and the costs stay wrong, silently.
- A table of exchange rates by date: more than needed now; the rate of the reception is what the supplier invoice
  will use. It can come later and fill `dTauxChange`.
- Converting the amounts of the reception itself: SkyAI reads them in the supplier's currency.

## Consequences
- Code that posts purchases into the stock asks `ReceptionStockService.rate(rec)`; the company currency is read
  through the `company_currency` callable given to the purchasing services (company profile, CAD when none).
- The test `test_currency_other_than_cad_is_a_warning` became `test_a_reception_in_another_currency_needs_its_rate`.
