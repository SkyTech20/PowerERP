"""Reading an import file and mapping its columns (docs/decisions/0041 §2.4): pure functions, no database.

- read_table(filename, content): the header and the rows of a CSV (UTF-8, UTF-16 / 32 with their mark, else Windows-1252; `;`, `,` or tab, the one
  the header uses most) or of the first sheet of an Excel workbook (.xlsx / .xlsm). The header is the first non-empty
  row; an empty header is named "Column <n>", a repeated one gets " (2)"; fully empty rows are skipped; each row keeps
  its line number in the file. Control characters (NUL...) are removed, headers included; tabs and the line breaks of
  a quoted cell are kept. 422 invalid_file/file (detail: type, unreadable, empty, too_large, too_many_rows).
- FIELDS: the fields an import of each kind can fill, REQUIRED the ones it must map; auto_mapping() proposes a field
  for each column from its header (English or French, accents, case and punctuation ignored); check_mapping() refuses
  an unknown column or field, a field mapped twice and a required field left out (422 .../mapping, detail = the
  column or field).
"""

from __future__ import annotations

import codecs
import csv
import io
import re
import unicodedata
import zipfile
from collections.abc import Iterable, Mapping
from datetime import date, datetime
from typing import Any

from powererp.core.errors import AppError

MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 10_000  # docs/decisions/0041 §2.4
KINDS = ("customers", "contacts", "leads")
EXCEL = (".xlsx", ".xlsm")
TEXT = (".csv", ".txt")

# removed from every cell, as in the public web form (crm/capture.py): PostgreSQL refuses a NUL; not \t, \n and \r
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

# the marks of a "Unicode text" of Excel or Notepad; UTF-32 first, its little-endian mark begins as UTF-16's
BOMS = (
    (codecs.BOM_UTF32_LE, "utf-32"),
    (codecs.BOM_UTF32_BE, "utf-32"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
)

Table = tuple[list[str], list[tuple[int, list[str]]]]

# the fields each kind can fill, in the order the screen shows them
FIELDS: Mapping[str, tuple[str, ...]] = {
    "customers": (
        "cExternalId",
        "cCode",
        "cName",
        "cLegalName",
        "cEmail",
        "cPhone",
        "cBusinessNo",
        "cAddress1",
        "cAddress2",
        "cCity",
        "cProvince",
        "cZipCode",
        "cCountry",
        "cLang",
        "cCurrency",
        "cTaxGroup",
        "cTermCode",
        "cSalesperson",
        "cTeam",
        "cCustomerType",
        "cStatus",
        "cNotes",
        "cContactName",
        "cContactEmail",
        "cContactPhone",
    ),
    "contacts": (
        "cCustomerExternalId",
        "cCustomer",
        "cName",
        "cTitle",
        "cEmail",
        "cPhone",
        "cMobile",
        "lBilling",
        "lPurchasing",
        "lPrimary",
    ),
    "leads": (
        "cExternalId",
        "cName",
        "cPartnerName",
        "cContactName",
        "cTitle",
        "cEmail",
        "cPhone",
        "cMobile",
        "cWebsite",
        "cAddress1",
        "cCity",
        "cProvince",
        "cZipCode",
        "cCountry",
        "cLang",
        "cTeam",
        "cSalesperson",
        "cSource",
        "cMedium",
        "cCampaign",
        "dExpectedRevenue",
        "cCurrency",
        "dExpectedClose",
        "cCustomer",
        "cNotes",
    ),
}
REQUIRED: Mapping[str, tuple[str, ...]] = {"customers": ("cName",), "contacts": ("cName",), "leads": ("cName",)}
# a contact names its customer by one of these (at least one must be mapped)
CONTACT_KEYS = ("cCustomerExternalId", "cCustomer")

# the headers recognized for each field (normalized: lower case, no accents, letters and digits only); the field's
# own name without its type letter is always recognized too (cExternalId -> "externalid")
_COMMON: dict[str, tuple[str, ...]] = {
    "cExternalId": ("id", "externalid", "idexterne", "extid", "externalkey", "cleexterne", "identifiantexterne"),
    "cEmail": ("email", "mail", "courriel", "adressecourriel", "emailaddress", "adresseemail"),
    "cPhone": ("phone", "telephone", "tel", "phonenumber", "numerodetelephone"),
    "cMobile": ("mobile", "cell", "cellulaire", "portable", "mobilephone"),
    "cAddress1": ("address", "address1", "adresse", "adresse1", "street", "rue"),
    "cAddress2": ("address2", "adresse2"),
    "cCity": ("city", "ville", "municipalite"),
    "cProvince": ("province", "state", "etat", "region"),
    "cZipCode": ("zip", "zipcode", "postalcode", "codepostal", "postcode"),
    "cCountry": ("country", "pays"),
    "cLang": ("lang", "language", "langue"),
    "cCurrency": ("currency", "devise", "monnaie"),
    "cSalesperson": ("salesperson", "owner", "representant", "vendeur", "proprietaire", "responsable"),
    "cTeam": ("team", "equipe", "salesteam"),
    "cNotes": ("notes", "note", "comments", "commentaires", "remarques"),
}
_BY_KIND: dict[str, dict[str, tuple[str, ...]]] = {
    "customers": {
        "cCode": ("code", "customercode", "codeclient", "customerno", "clientno", "numeroclient", "nodeclient"),
        "cName": (
            "name",
            "nom",
            "companyname",
            "company",
            "customer",
            "customername",
            "client",
            "nomclient",
            "entreprise",
            "societe",
            "organization",
            "organisation",
        ),
        "cLegalName": ("legalname", "nomlegal", "raisonsociale", "denominationsociale"),
        "cBusinessNo": (
            "neq",
            "businessnumber",
            "businessno",
            "bn",
            "numeroentreprise",
            "numerodentreprise",
            "nodentreprise",
            "taxid",
        ),
        "cTaxGroup": ("taxgroup", "groupetaxes", "groupedetaxes", "taxes"),
        "cTermCode": ("terms", "termcode", "paymentterms", "conditions", "conditionsdepaiement", "modalites"),
        "cCustomerType": ("type", "customertype", "typeclient", "typedeclient"),
        "cStatus": ("status", "statut"),
        "cContactName": ("contact", "contactname", "nomcontact", "nomducontact", "personnecontact"),
        "cContactEmail": ("contactemail", "courrielcontact", "courrielducontact"),
        "cContactPhone": ("contactphone", "telephonecontact", "telephoneducontact"),
    },
    "contacts": {
        "cCustomerExternalId": ("customerexternalid", "idexterneclient", "clientidexterne", "customerid"),
        "cCustomer": ("customer", "customercode", "client", "codeclient", "company", "entreprise"),
        "cName": ("name", "nom", "contact", "contactname", "fullname", "nomcomplet", "nomducontact"),
        "cTitle": ("title", "titre", "jobtitle", "fonction", "poste"),
        "lBilling": ("billing", "invoices", "facturation", "factures"),
        "lPurchasing": ("purchasing", "buyer", "achats", "acheteur"),
        "lPrimary": ("primary", "main", "principal", "maincontact", "contactprincipal"),
    },
    "leads": {
        "cName": ("name", "nom", "title", "titre", "subject", "sujet", "opportunity", "opportunite", "lead", "piste"),
        "cPartnerName": (
            "company",
            "companyname",
            "entreprise",
            "societe",
            "organization",
            "organisation",
            "partnername",
            "account",
            "compte",
        ),
        "cContactName": ("contact", "contactname", "nomcontact", "nomducontact", "fullname"),
        "cTitle": ("fonction", "poste"),
        "cWebsite": ("website", "web", "siteweb", "site", "url"),
        "cSource": ("source", "utmsource"),
        "cMedium": ("medium", "utmmedium", "canal"),
        "cCampaign": ("campaign", "campagne", "utmcampaign"),
        "dExpectedRevenue": ("expectedrevenue", "revenue", "amount", "montant", "revenuprevu", "valeur", "value"),
        "dExpectedClose": ("expectedclose", "closedate", "datedeclotureprevue", "datecloture", "echeance"),
        "cCustomer": ("customer", "customercode", "codeclient", "client"),
    },
}

_EMPTY_HEADER = "Column {n}"


# ---------------------------------------------------------------- reading the file
def _cell(value: Any) -> str:
    """A cell as text: an integer number without ".0", a date as YYYY-MM-DD (a time only when there is one)."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, datetime):
        return value.date().isoformat() if value.time() == datetime.min.time() else value.isoformat(sep=" ")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return CONTROL.sub("", str(value)).strip()


def _excel(content: bytes) -> list[list[str]]:
    from openpyxl import load_workbook  # the export library of the app (requirements.txt)
    from openpyxl.utils.exceptions import InvalidFileException

    try:
        book = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except (zipfile.BadZipFile, InvalidFileException, KeyError, OSError, ValueError):
        raise AppError("invalid_file", "file", detail="unreadable") from None
    try:
        if not book.worksheets:
            return []
        rows = []
        for values in book.worksheets[0].iter_rows(values_only=True):
            rows.append([_cell(v) for v in values])
            if len(rows) > MAX_ROWS + 50:  # the header and some empty rows above it: past that, too many rows
                break
        return rows
    finally:
        book.close()


def _decode(content: bytes) -> str:
    for bom, encoding in BOMS:
        if content.startswith(bom):
            try:
                return content.decode(encoding)
            except UnicodeDecodeError:
                raise AppError("invalid_file", "file", detail="unreadable") from None
    if content.count(0) * 4 > len(content):  # UTF-16 without its mark (or not a text): never read as another one
        raise AppError("invalid_file", "file", detail="unreadable")
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return content.decode("cp1252", errors="replace")  # an export of Excel in French Windows


def _csv(content: bytes) -> list[list[str]]:
    data = CONTROL.sub("", _decode(content))
    first = next((line for line in data.splitlines() if line.strip()), "")
    delimiter = max((";", ",", "\t"), key=first.count) if first else ","
    try:
        return [[c.strip() for c in row] for row in csv.reader(io.StringIO(data, newline=""), delimiter=delimiter)]
    except csv.Error:
        raise AppError("invalid_file", "file", detail="unreadable") from None


def _headers(cells: list[str]) -> list[str]:
    out: list[str] = []
    for i, cell in enumerate(cells, 1):
        name = cell.strip() or _EMPTY_HEADER.format(n=i)
        base, n = name, 2
        while name in out:
            name, n = f"{base} ({n})", n + 1
        out.append(name)
    return out


def read_table(filename: str, content: bytes) -> Table:
    """(headers, [(line number, cells as long as the headers)]) of the file; 422 invalid_file/file."""
    name = (filename or "").lower()
    if len(content) > MAX_BYTES:
        raise AppError("invalid_file", "file", detail="too_large")
    if name.endswith(EXCEL):
        rows = _excel(content)
    elif name.endswith(TEXT) or "." not in name.rsplit("/", 1)[-1]:
        rows = _csv(content)
    else:
        raise AppError("invalid_file", "file", detail="type")
    numbered = [(i, r) for i, r in enumerate(rows, 1) if any(c.strip() for c in r)]
    if not numbered:
        raise AppError("invalid_file", "file", detail="empty")
    head_no, head = numbered[0]
    while head and not head[-1].strip():  # the empty cells right of the header (an Excel sheet's used range)
        head = head[:-1]
    headers = _headers(head)
    body = [(no, (cells + [""] * len(headers))[: len(headers)]) for no, cells in numbered[1:] if no > head_no]
    if not body:
        raise AppError("invalid_file", "file", detail="empty")
    if len(body) > MAX_ROWS:
        raise AppError("invalid_file", "file", detail="too_many_rows")
    return headers, body


# ---------------------------------------------------------------- the mapping of the columns
def header_key(value: str) -> str:
    """A header compared with the known ones: lower case, without accents, letters and digits only."""
    plain = "".join(ch for ch in unicodedata.normalize("NFKD", value or "") if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]", "", plain.lower())


# a field whose own name means something else in a file of this kind (a lead's "Title" is the lead's name)
_OWN: dict[tuple[str, str], str] = {("leads", "cTitle"): "jobtitle"}


def _names(kind: str) -> dict[str, tuple[str, ...]]:
    out = {}
    for f in FIELDS[kind]:
        own = _OWN.get((kind, f)) or header_key(re.sub(r"^[cdlib](?=[A-Z])", "", f))
        out[f] = (own, *_BY_KIND[kind].get(f, ()), *_COMMON.get(f, ()))
    return out


def auto_mapping(kind: str, headers: Iterable[str]) -> dict[str, str]:
    """{column: field} proposed from the headers ("" = not imported); a field is given to one column only (the
    first whose header names it, exact names before the other ones)."""
    names = _names(kind)
    out = {h: "" for h in headers}
    taken: set[str] = set()
    for rank in range(2):  # 0: the field's own name, 1: the synonyms
        for h in out:
            if out[h]:
                continue
            key = header_key(h)
            for f, known in names.items():
                if f in taken:
                    continue
                if (rank == 0 and key == known[0]) or (rank == 1 and key in known[1:]):
                    out[h] = f
                    taken.add(f)
                    break
    return out


def check_mapping(kind: str, mapping: Any, headers: list[str]) -> dict[str, str]:
    """The mapping sent by the screen, checked: {column: field or ""} for every column of the file."""
    if not isinstance(mapping, Mapping):
        raise AppError("invalid_value", "mapping")
    out = {h: "" for h in headers}
    seen: set[str] = set()
    for column, field in mapping.items():
        if column not in out:
            raise AppError("invalid_value", "mapping", detail=str(column))
        field = str(field or "")
        if not field:
            continue
        if field not in FIELDS[kind]:
            raise AppError("invalid_choice", "mapping", detail=field)
        if field in seen:
            raise AppError("duplicate", "mapping", detail=field)
        seen.add(field)
        out[column] = field
    for field in REQUIRED[kind]:
        if field not in seen:
            raise AppError("required", "mapping", detail=field)
    if kind == "contacts" and not seen & set(CONTACT_KEYS):
        raise AppError("required", "mapping", detail="cCustomer")
    return out


def mapped(mapping: Mapping[str, str], headers: list[str], cells: Mapping[str, str]) -> dict[str, str]:
    """{field: value} of a row (the cells keyed by column), trimmed; the columns not imported are left out."""
    return {f: str(cells.get(h) or "").strip() for h in headers if (f := mapping.get(h))}
