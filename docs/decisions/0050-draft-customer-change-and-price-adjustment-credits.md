# 0050 - Another customer on a draft; a price-adjustment credit does not consume the quantity

- **Status:** Accepted
- **Date:** 2026-12-27
- **Decided by:** user (phase 1 plan), powererp-developer
- **Supersedes:** the part of 0013 that counts the quantity of a price-adjustment credit line

## Context
The audit of the sales found amounts that were wrong without any warning:
- changing the customer of a draft kept the prices, the currency and the terms of the old one, or relabelled an amount
  in CAD as the same number in USD;
- a credit note that only lowered a price used up the quantity of its line: the goods could no longer come back and the
  rest of the amount could no longer be credited;
- payment terms typed on a new invoice were replaced by the customer's;
- a back-dated invoice sold a lot expired since.

## Decision
**Another customer on a draft (invoice or quote).** The currency, language, ship-to, taxes, terms and prices become the
new customer's. A header value sent with the new customer is kept only when it differs from the stored one: the same
value sent back cannot be told from the old customer's, it is replaced. Every header field that changed is listed in
`customerChange.header` (`cField`, `before`, `after`) and in the notice of the screen. A line priced by the resolver is priced again. A
price typed by hand is kept only when the currency is the same, and is listed in the answer; when the currency changes
it is dropped, and a line the resolver cannot price is refused on save (422 `required`), a warning in the preview.
- The request may say whose prices its lines carry: `cPricedFor` (a customer code, never stored; the screens send it).
  A draft is answered with it (GET, POST, PUT, calc, reprice). Without `lines` it is ignored: the stored lines are the stored
  customer's. When it names the new customer and the currency changes, a line that still has its stored price is kept
  (and reported) when it is sent as typed (`cPriceSource` = `manual`): the same number typed again in the new currency.
  Else it is priced again, or refused when the resolver has no price. Without `cPricedFor`, the prices equal to the
  stored ones are the old customer's, any other price is one typed for the new one. So a client that changes a price
  sends `cPriceSource` = `manual` on its line, or leaves `cPricedFor` out.
- The answer of a calculation, a create or an update has `customerChange` (`cFrom`, `cTo`, `cCurrencyFrom`,
  `cCurrencyTo`, `kept`: line numbers, `lines`: before / after and `cAction` = `repriced`, `kept`, `no_price`). Never
  stored, absent when nothing changed.
- A sent quote (revision 2 and up) or a quote of an opportunity still refuses another customer; a changed quote loses
  its approval. A credit note keeps the customer of its invoice.

**Credits.** A credit line is a price adjustment when nothing comes back (`lReturn` false) and its net price is below
the invoice line's. It credits an amount and leaves the quantity to return. Any other line takes its quantity. The
amount credited on a line, and each tax, never exceed what is left of them, to the cent; the last credit takes exactly
the rest. More is refused (422 `over_credit_amount`), no longer lowered in silence. The kind is read from the line (no
column, no migration), so it also holds for the notes already posted.
After an adjustment, the empty price of a returned line is what is left of the amount per unit left.
When all the goods came back at a lower price, another credit note proposes the amount kept back (a restocking fee): it
is a draft, `keptBack` names these lines and the screen says it; the user deletes them to keep the amount.

**Payment term.** A term typed is kept and must be a term of the company, `N<days>` or the customer's own code
(422 `unknown_ref` / `cTermCode`); empty = the customer's. Same rule for quotes. The code already on a draft is never
refused, even when nobody knows it any more: the preview warns, and the invoice is due on its own date.

**Expiry.** A lot must not be expired on the invoice's date nor today (company time, 0019).

**Creation.** `Idempotency-Key` is accepted (optional) on the creation of invoices and quotes (0042).

## Rejected alternatives
- A stored "kind" on the credit lines: a migration, and the kind of the notes already posted would be a guess written
  in the database; the net price against the invoice's gives the same answer.
- Converting the typed prices with an exchange rate: a negotiated price is not a conversion, and no rate is kept.
- Refusing to change the customer of a draft: users do it to correct a mistake.

## Consequences
- A credit without a return at the invoice's full price (goods lost, not returned) still consumes the quantity.
- A client of the API that changes `cCustomer` must read `customerChange`.
- A new sales document that can change customer uses `powererp/modules/sales/customer_change.py`.
