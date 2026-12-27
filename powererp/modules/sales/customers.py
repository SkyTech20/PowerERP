"""Customers (V1): who the company sells to (B2B), where the goods go and who receives the invoices.

What a customer gives the rest of Sales:
- the language of its invoices (FR / EN) and its billing address;
- its tax group (QC = GST + QST), unless the ship-to address of the invoice has its own: the taxes follow the
  place of delivery; a tax exemption number is printed on the invoice;
- its price list (V2: its prices and discounts) and its default discount;
- its payment terms (printed; no receivables in this phase) and the warehouse its orders are shipped from;
- its ship-to addresses (one is the default) and its contacts (those flagged "billing" receive them).

Customers v2 (docs/decisions/0041 section 2.2):
- cStatus prospect / active / on_hold / archived; lActive is derived (false only when archived): a request that
  changes only lActive (the older screens and clients) archives / reactivates the customer;
- cCurrency (ISO 4217, the company's when empty): the currency of its documents; changing it is refused while the
  customer has an open document (409 currency_in_use; today: a sales invoice, as no payment is recorded yet);
- cExternalId (import key, unique per company ignoring case, 409 duplicate), cSalesperson / cTeam (record scope),
  cCustomerType, credit limit and hold (a hold needs its reason), cEmailNorm / cNameNorm (duplicate detection),
  iVersion (a PUT that sends another iVersion is 409 stale_version, detail = the current one; each save adds 1);
- contacts: cUid (stable UUID, kept on save; a uid the customer does not have is a new contact), lBilling (alias
  lInvoices, one release), lPurchasing, lPrimary (one per customer), cMobile;
- the record scope of the caller (powererp/core/record_scope.py): the list, the item and the lookup show only the
  customers of the scope; another one is 404;
- the automatic code (docs/decisions/0039 2.6): an empty code, or the preview of next_code(), takes the next number
  of the sequence CUSTOMER with the company's prefix and digits (C-00001), skipping the codes already typed; a typed
  code is kept as typed.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Any, cast

from powererp import schemas as S
from powererp.core.errors import AppError, NotFound
from powererp.core.http import require
from powererp.core.record_scope import EVERYTHING, RecordScope
from powererp.core.values import int_in, number, text
from powererp.modules.common.crud import CrudService
from powererp.modules.common.forms import Row
from powererp.modules.common.registry import ReferenceRegistry
from powererp.store import Store

from .customers_repository import CONTACT_SORTS, PLACE, CustomerStore, new_uid, upgrade_contact
from .normalize import normalize_business_no, normalize_email, normalize_name, normalize_phone

EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
CURRENCY = re.compile(r"^[A-Z]{3}$")
CODE_SEQUENCE = "CUSTOMER"  # doc_sequences.doc_type of the automatic customer codes
ARCHIVED = "archived"
MAX_CONTACTS = 200  # the largest page of the contacts
# the class defines list(): its annotations name the builtin through these
Rows = list[Row]
Codes = list[str]
Labels = tuple[list[dict], int]


def check_email(value: str, field: str, detail: str | None = None) -> str:
    """An optional e-mail address: empty, or something@domain.tld (trimmed)."""
    value = text(value).strip()
    if value and not EMAIL.match(value):
        raise AppError("invalid_email", field, detail=detail)
    return value


class CustomerService(CrudService):
    kind = "customer"
    children = {"addresses": S.CUSTOMER_ADDRESS, "contacts": S.CUSTOMER_CONTACT}

    def __init__(self, repo: Store, refs: dict[str, Any], references: ReferenceRegistry):
        """refs: finders given by the container: tax_groups, warehouses, price_lists; and optionally
        record_scope() -> RecordScope (all when missing), company_currency() -> str (CAD), currency_in_use(code)
        -> bool (the customer has an open document), numbering (next / peek of doc_sequences),
        code_format() -> (prefix, digits) for the automatic codes, contacts_limit(adding) (the plan's limit of
        active contacts: 409 limit_reached) and contacts_lock() (the lock that limit is checked under)."""
        super().__init__(repo, S.CUSTOMER, S.DEFAULTS["customers"])
        self.refs = refs
        self.references = references
        references.register("tax_group", self.uses_tax_group)
        references.register(
            "price_list", lambda code: bool(self.using_price_list(code)) or bool(self.using_tier_list(code))
        )

    # ---------------------------------------------------------- record scope
    def scope(self) -> RecordScope:
        fn = self.refs.get("record_scope")
        return fn() if fn is not None else EVERYTHING

    def list(self) -> Rows:
        """The customers of the caller's record scope (every one for `all`)."""
        sc = self.scope()
        if sc.is_all:
            return self.repo.all()
        rows = self.repo.all(where=lambda c: sc.where(c["cSalesperson"], c["cTeam"]))
        return [r for r in rows if sc.allows(r.get("cSalesperson"), r.get("cTeam"))]

    def get(self, *key_values: str) -> Row:
        """The customer, 404 when unknown or outside the caller's record scope (its existence does not leak)."""
        row = self.find(*key_values)
        if row is None or not self.scope().allows(row.get("cSalesperson"), row.get("cTeam")):
            raise NotFound()
        return row

    def lookup(self, args: Mapping[str, str] | None = None) -> Labels:
        """The active customers of the caller's scope (code + name): the customer fields of the documents."""
        sc = self.scope()
        rows = self.repo.all(
            lines=False, where=None if sc.is_all else lambda c: sc.where(c["cSalesperson"], c["cTeam"])
        )
        return [
            {"code": r["cCode"], "label": text(r.get("cName"))}
            for r in rows
            if r.get("lActive") and sc.allows(r.get("cSalesperson"), r.get("cTeam"))
        ], 200

    # ---------------------------------------------------------- the contacts of all the customers
    def contacts(self, args: Mapping[str, str]) -> Row:
        """The contacts of the active customers of the caller's scope (the screen crm.contacts, read only: a contact is
        written in its customer's form): ?q=&customer=&page=&size=&sort= (at most 200 a page)."""
        page = max(1, int_in(args.get("page") or 1, "page"))
        size = max(1, min(int_in(args.get("size") or 25, "size"), MAX_CONTACTS))
        sort = text(args.get("sort")) or "cContact"
        if sort.removeprefix("-") not in CONTACT_SORTS:
            raise AppError("invalid_choice", "sort")
        repo = cast(CustomerStore, self.repo)
        q, customer = text(args.get("q")), text(args.get("customer"))
        total, items = repo.contacts_page(q, customer, page, size, sort, self.scope())
        return {"total": total, "page": page, "size": size, "items": items}

    # ---------------------------------------------------------- automatic code
    def _code_format(self) -> tuple[str, int]:
        fn = self.refs.get("code_format")
        prefix, digits = fn() if fn is not None else (S.CUSTOMER_PREFIX, S.CUSTOMER_DIGITS)
        return prefix, digits

    def next_code(self) -> str:
        """The code the next customer would get (a preview: the number is taken only on save)."""
        numbering = self.refs.get("numbering")
        if numbering is None:
            return ""
        prefix, digits = self._code_format()
        first = numbering.peek(CODE_SEQUENCE)
        for no in range(first, first + 1000):  # the codes typed by hand in the series are skipped, as on save
            code = f"{prefix}{no:0{digits}d}"
            if self.find(code) is None:
                return code
        return f"{prefix}{first:0{digits}d}"

    def _take_code(self) -> str:
        """The next free automatic code (the sequence row stays locked until the end of the request)."""
        numbering = self.refs["numbering"]
        prefix, digits = self._code_format()
        for _ in range(10_000):  # codes typed by hand in the series are skipped
            code = f"{prefix}{numbering.next(CODE_SEQUENCE):0{digits}d}"
            if self.find(code) is None:
                return code
        raise AppError("conflict", "cCode", status=409)

    def create(self, payload: Row) -> Row:
        code = text(payload.get("cCode")).strip()
        if self.refs.get("numbering") is not None and (not code or code.upper() == self.next_code().upper()):
            # One lock order, as the import: the company (the contacts limit), then the code sequence. The limit is
            # still checked by _fill, with the contacts kept and after the other refusals
            lock = self.refs.get("contacts_lock")
            if lock is not None:
                lock()
            payload = {**payload, "cCode": self._take_code()}
        return super().create(payload)

    # ---------------------------------------------------------- save
    def _fill(self, row: Row, payload: Row, is_new: bool) -> Row:
        prior = copy.deepcopy(row)
        if is_new:
            row.update(
                {
                    "cEmailNorm": "",
                    "cNameNorm": "",
                    "cPhoneNorm": "",
                    "cBusinessNoNorm": "",
                    "cMergedInto": "",
                    "iVersion": 0,
                }
            )
        if isinstance(payload.get("contacts"), list):  # the alias lInvoices of lBilling (one release)
            payload = {
                **payload,
                "contacts": [upgrade_contact(c) if isinstance(c, dict) else c for c in payload["contacts"]],
            }
        super()._fill(row, payload, is_new)  # cleans the fields and runs validate()
        self._status(row, prior)
        self._contacts_limit(row, {} if is_new else prior)
        self._currency(row, prior, is_new)
        self._contact_uids(row, prior.get("contacts") or [])
        row["cEmailNorm"] = normalize_email(row["cEmail"])
        row["cNameNorm"] = normalize_name(row["cName"])
        row["cPhoneNorm"] = normalize_phone(row["cPhone"])  # the import's duplicate detection (0041 §2.4)
        row["cBusinessNoNorm"] = normalize_business_no(row["cBusinessNo"])
        return row

    @staticmethod
    def _status(row: Row, prior: Row) -> None:
        """lActive follows cStatus (false only when archived); a change of lActive alone archives / reactivates."""
        if row["cStatus"] == prior.get("cStatus") and bool(row["lActive"]) != bool(prior.get("lActive")):
            row["cStatus"] = "active" if row["lActive"] else ARCHIVED
        row["lActive"] = row["cStatus"] != ARCHIVED

    def _contacts_limit(self, row: Row, prior: Row) -> None:
        """The Free plan's limit of active contacts (docs/decisions/0040 §6, 0041 §2.2): a save that adds active
        contacts (new ones, or a customer reactivated with its contacts) asks refs contacts_limit(adding), which
        answers 409 limit_reached/contacts over the limit. Removing or archiving frees places. An active customer
        counts its contacts, and 1 when it has none (the customer itself)."""
        check = self.refs.get("contacts_limit")
        if check is None:
            return

        def active(r: Row) -> int:
            return max(1, len(r.get("contacts") or [])) if r.get("lActive") else 0

        adding = active(row) - active(prior)
        if adding > 0:
            check(adding)

    def _currency(self, row: Row, prior: Row, is_new: bool) -> None:
        currency = text(row.get("cCurrency")).strip().upper()
        if not currency:
            fn = self.refs.get("company_currency")
            currency = text(fn() if fn is not None else "").strip().upper() or "CAD"
        if not CURRENCY.match(currency):
            raise AppError("invalid_value", "cCurrency")
        row["cCurrency"] = currency
        before = text(prior.get("cCurrency")).upper()
        in_use = self.refs.get("currency_in_use")
        if not is_new and before and before != currency and in_use is not None and in_use(row["cCode"]):
            raise AppError("currency_in_use", "cCurrency", status=409, detail=before)

    @staticmethod
    def _contact_uids(row: Row, before: Iterable[Row]) -> None:
        """A contact keeps its uid: one sent back with a uid of this customer keeps it; one without a uid takes the
        uid of the contact it was (same e-mail, else same name) when that one is not sent back; the others get a
        new one (a uid of another customer is never taken)."""
        known = {text(c.get("cUid")): c for c in before if text(c.get("cUid"))}
        contacts = row.get("contacts", [])
        sent = {text(c.get("cUid")) for c in contacts} & set(known)
        free = [c for uid, c in known.items() if uid not in sent]
        used: set[str] = set()
        for c in contacts:
            uid = text(c.get("cUid")).strip()
            if uid in known and uid not in used:
                used.add(uid)
                continue
            match = next(
                (
                    f
                    for f in free
                    if (c["cEmail"] and f.get("cEmail", "").lower() == c["cEmail"].lower())
                    or (not c["cEmail"] and f.get("cName", "").lower() == c["cName"].lower())
                ),
                None,
            )
            if match is not None:
                free.remove(match)
                c["cUid"] = match["cUid"]
            else:
                c["cUid"] = new_uid()
            used.add(c["cUid"])

    def update(self, key_values: Iterable[str], payload: Row) -> Row:
        """A PUT: the row read locked, the stale check on iVersion (when sent), then saved with iVersion + 1."""
        keys = list(key_values)
        current = self.repo.get_for_update(*keys)
        if current is None or not self.scope().allows(current.get("cSalesperson"), current.get("cTeam")):
            raise NotFound()
        sent = payload.get("iVersion")
        if sent is not None and text(sent) != "":
            try:
                version = int(text(sent))
            except ValueError:
                raise AppError("invalid_value", "iVersion") from None
            if version != int(current.get("iVersion") or 0):
                raise AppError("stale_version", "iVersion", status=409, detail=str(current.get("iVersion") or 0))
        row = self._fill(copy.deepcopy(current), payload, False)
        row["iVersion"] = int(current.get("iVersion") or 0) + 1
        self.repo.update(row, [current[k] for k in self.keys])
        return row

    def duplicates(self, email: str = "", name: str = "", exclude: str = "") -> Rows:
        """The customers that may be the same as this e-mail / name (a warning, never a block): the same normalized
        e-mail (the customer's or a contact's), or a similar normalized name; inside the caller's scope."""
        email_norm, name_norm = normalize_email(email), normalize_name(name)
        if not email_norm and not name_norm:
            raise AppError("required", "email", detail="email or name")
        sc = self.scope()
        where = None if sc.is_all else (lambda c: sc.where(c["cSalesperson"], c["cTeam"]))
        repo: Any = self.repo  # CustomerStore (a fake in the unit tests)
        return repo.duplicates(email_norm, name_norm, exclude=text(exclude).strip(), scope=where)

    # ---------------------------------------------------------- references
    def _uses(self, field: str, code: str) -> bool:
        return any(r[field].upper() == code.upper() for r in self.repo.all(lines=False))

    def using_price_list(self, code: str) -> Codes:
        """The customers paying the prices of a price list (their own list)."""
        return [r["cCode"] for r in self.repo.all(lines=False) if r["cPriceList"].upper() == code.upper()]

    def using_tier_list(self, code: str) -> Codes:
        """The customers whose quantity tiers are this list (decision 0041 §3)."""
        return [r["cCode"] for r in self.repo.all(lines=False) if text(r.get("cTierList")).upper() == code.upper()]

    def uses_tax_group(self, code: str) -> bool:
        return self._uses("cTaxGroup", code) or any(
            a["cTaxGroup"].upper() == code.upper() for r in self.repo.all() for a in r.get("addresses", [])
        )

    def keep_child(self, key: str, line: Row) -> bool:
        if key == "addresses":
            return any(text(line.get(f)) for f in ("cCode", "cName", "cAddress1", "cCity"))
        return any(text(line.get(f)) for f in ("cName", "cEmail", "cPhone"))

    def _tax_group(self, value: str, field: str, detail: str | None = None) -> str:
        group = self.refs["tax_groups"](value)
        if group is None:
            raise AppError("unknown_ref", field, detail=f"{detail}: {value}" if detail else None)
        return str(group["cCode"])

    # ---------------------------------------------------------- rules
    def validate(self, row: Row, is_new: bool) -> None:
        require(row, "cName", "cTaxGroup")
        row["cCode"] = row["cCode"].strip().upper()
        self._check_v2(row)
        row["cTaxGroup"] = self._tax_group(row["cTaxGroup"], "cTaxGroup")
        if row["cWarehouse"]:
            wh = self.refs["warehouses"](row["cWarehouse"])
            if wh is None:
                raise AppError("unknown_ref", "cWarehouse")
            row["cWarehouse"] = wh["cCode"]
        # its own list (kind customer) and its quantity tiers (kind tier), decision 0041 §3
        for field, kind in (("cPriceList", "customer"), ("cTierList", "tier")):
            if row.get(field):
                plist = self.refs["price_lists"](row[field])
                if plist is None:
                    raise AppError("unknown_ref", field)
                if (plist.get("cKind") or "customer") != kind:
                    raise AppError("invalid_choice", field, detail=kind)
                row[field] = plist["cCode"]
        if text(row["dDiscountPct"]) and not 0 <= number(row["dDiscountPct"]) <= 100:
            raise AppError("out_of_range", "dDiscountPct", detail="0-100")
        row["cEmail"] = check_email(row["cEmail"], "cEmail")
        row["cProvince"] = row["cProvince"].strip().upper()
        row["cCountry"] = row["cCountry"].strip().upper()
        self._check_addresses(row)
        self._check_contacts(row)

    def _check_addresses(self, row: Row) -> None:
        seen = set()
        addresses = row.get("addresses", [])
        for i, a in enumerate(addresses, 1):
            a["cCode"] = a["cCode"].strip().upper()
            if not a["cCode"]:
                raise AppError("required", "addresses", detail=f"line {i}: cCode")
            if a["cCode"] in seen:
                raise AppError("duplicate", "addresses", detail=f"line {i}: {a['cCode']}")
            seen.add(a["cCode"])
            if not a["cAddress1"]:
                raise AppError("required", "addresses", detail=f"line {i}: cAddress1")
            a["cName"] = a["cName"] or row["cName"]
            a["cProvince"] = a["cProvince"].strip().upper()
            a["cCountry"] = (a["cCountry"].strip() or row["cCountry"]).upper()
            if a["cTaxGroup"]:
                a["cTaxGroup"] = self._tax_group(a["cTaxGroup"], "addresses", f"line {i}")
        defaults = [a for a in addresses if a["lDefault"]]
        if len(defaults) > 1:
            raise AppError("one_default", "addresses")
        if addresses and not defaults:
            addresses[0]["lDefault"] = True

    def _check_v2(self, row: Row) -> None:
        """The fields of customers v2: external id, salesperson / team, credit."""
        row["cExternalId"] = row["cExternalId"].strip()
        row["cBusinessNo"] = row["cBusinessNo"].strip()
        if row["cExternalId"]:
            finder = getattr(self.repo, "external_id_owner", None)
            owner = (
                finder(row["cExternalId"])
                if finder is not None
                else next(
                    (
                        r["cCode"]
                        for r in self.repo.all(lines=False)
                        if text(r.get("cExternalId")).lower() == row["cExternalId"].lower()
                    ),
                    None,
                )
            )
            if owner is not None and owner.upper() != row["cCode"]:
                raise AppError("duplicate", "cExternalId", status=409, detail=owner)
        row["cSalesperson"] = row["cSalesperson"].strip()
        row["cTeam"] = row["cTeam"].strip().upper()
        row["cCustomerType"] = row["cCustomerType"].strip().upper()
        if text(row["dCreditLimit"]) and number(row["dCreditLimit"]) < 0:
            raise AppError("negative", "dCreditLimit")
        row["cCreditHoldReason"] = row["cCreditHoldReason"].strip()
        if row["lCreditHold"] and not row["cCreditHoldReason"]:
            raise AppError("required", "cCreditHoldReason")

    @staticmethod
    def _check_contacts(row: Row) -> None:
        contacts = row.get("contacts", [])
        for i, c in enumerate(contacts, 1):
            if not c["cName"]:
                raise AppError("required", "contacts", detail=f"line {i}: cName")
            c["cEmail"] = check_email(c["cEmail"], "contacts", f"line {i}")
            if c["lBilling"] and not c["cEmail"]:
                raise AppError("required", "contacts", detail=f"line {i}: cEmail")
        if sum(1 for c in contacts if c["lPrimary"]) > 1:
            raise AppError("one_primary", "contacts")

    def before_delete(self, row: Row) -> None:
        self.references.check(self.kind, row["cCode"])  # the invoices (V3)

    def view(self, row: Row, full: bool = True) -> Row:
        if full:
            # lInvoices: the alias of lBilling, kept for one release (docs/decisions/0041 section 2.2)
            return {**row, "contacts": [{**c, "lInvoices": c["lBilling"]} for c in row.get("contacts", [])]}
        return {**row, "iAddresses": len(row.get("addresses", []))}

    # ---------------------------------------------------------- what the invoices use
    def ship_to(self, customer: Row, code: str = "") -> Row | None:
        """A ship-to address of the customer (its default one when no code is given); None if it has none."""
        addresses = customer.get("addresses", [])
        if code:
            return next((a for a in addresses if a["cCode"].upper() == code.upper()), None)
        return next((a for a in addresses if a["lDefault"]), addresses[0] if addresses else None)

    def merged_ship_to(self, master: str, merged: Sequence[str], rev: Row) -> str:
        """The code, on the master of a merge, of the place where a quote revision of a merged customer delivers
        (CustomerStore.ship_to_place); "" when it is where the master receives by default. A quote with no ship-to
        address delivers to its bill-to address, the main one of the merged customer: under the code of that customer
        when the master receives elsewhere by default (its main address when it has no ship-to address). An address
        with no street is none: it cannot be a ship-to address."""
        store = cast(CustomerStore, self.repo)
        into = self.find(master) or {}
        if not rev["ship_to"]:
            place = {**(rev["bill_to_address"] or {}), "cCode": merged[0]}
            default = self.ship_to(into) or into
            where = [k for k in PLACE if k != "cName"]
            if not text(place.get("cAddress1")) or all(text(default.get(k)) == text(place.get(k)) for k in where):
                return ""
            return store.ship_to_place(master, merged, place, own=into)
        place = {**(rev["ship_to_address"] or {}), "cCode": rev["ship_to"]}
        if not any(text(v) for k, v in place.items() if k != "cCode"):
            return ""
        was = self.find(merged[0]) or {}
        tax_group = text(rev["tax_group"]) if text(rev["tax_group"]) != text(was.get("cTaxGroup")) else ""
        return store.ship_to_place(master, merged, place, tax_group, own=into)

    def tax_group_for(self, customer: Row, ship_to: str = "") -> str:
        """The taxes follow the place of delivery: the ship-to address's tax group, else the customer's."""
        address = self.ship_to(customer, ship_to)
        return (address or {}).get("cTaxGroup") or customer["cTaxGroup"]

    def invoice_emails(self, customer: Row) -> Codes:
        """Where the invoices go: the contacts flagged "billing", else the customer's e-mail."""
        emails = [c["cEmail"] for c in customer.get("contacts", []) if c.get("lBilling") and c["cEmail"]]
        return emails or ([customer["cEmail"]] if customer["cEmail"] else [])

    def addresses_lookup(self, code: str) -> Labels:
        """The ship-to addresses of a customer (code + name, city)."""
        customer = self.find(code) if text(code) else None
        rows = [
            {"code": a["cCode"], "label": ", ".join(x for x in (a["cName"], a["cCity"]) if x)}
            for a in (customer or {}).get("addresses", [])
        ]
        return rows, 200

    def terms_lookup(self) -> Labels:
        """The payment terms already typed on customers (code + description)."""
        seen: dict[str, str] = {}
        for c in self.repo.all(lines=False):
            if c["cTermCode"] and c["cTermCode"] not in seen:
                seen[c["cTermCode"]] = c["cTermDesc"]
        return [{"code": k, "label": v} for k, v in sorted(seen.items())], 200
