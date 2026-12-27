"""The prospects of the CRM as persons of the privacy module (Law 25; docs/decisions/0039 §7, 0045 C9): lead:<no>,
the number of the lead (iNo) shown on the screens.

Limited to the company of the caller's session (tenant.company_id()), not to the whole account as the other kinds: a
number is unique in a company only, so lead:12 would name one lead per company. An administrator of several companies
switches the company. Every branch and every salesperson: an administrator function, the record scope does not apply
(0045 C2). The statements run in the owner's session (service.py), so each one keeps the company itself.

Anonymize (LeadPersons.anonymize) cannot be undone. How the person is recognized: matching.py.
- emptied: the prospect fields (PROSPECT), the normalized e-mail and phone, the link to the customer's contact, the
  external id when it repeats the person;
- replaced by "Anonymized" wherever the lead's own texts repeat the person's data (Scrubber): its title, notes, closing
  note and referrer, its messages, activities and tracked texts (never a tracked code, figure or user name). The body
  of an incoming e-mail is replaced whole, and so are all the notes of a lead of the web form: they start as the
  prospect's own message, and no copy of it is kept to tell it from what the staff added;
- its own copies: the import rows that made or updated it, its web form submission (the address HMAC and the key made
  from the fields), its possible duplicates (a pair names who it was), the reminders of the outbox, the answers kept
  for Idempotency-Key and the audit events of its routes (_events);
- the other copies of the company, only by an e-mail or a phone that no other live record holds (`held`): the import
  rows whose mapped e-mail or phone is the person's and that carry no other name (emptied; of a customers' import, only
  the contact's cells), the cell that quotes them in another row, the text searched by a saved view and, in service.py,
  the other audit events. A row with only the same name, or of an import not mapped yet, is never changed: the file
  lists it as "to check" (0045 C9);
- kept: number, type, status, stage, team, salesperson, amounts, probability, sources, dates, the customer's code; and
  the consent and its date (the proof, CASL), with the opt-out set: nothing is sent any more.
The customer linked, its contacts and its quotes are other records: never changed here (0017 for the quotes sent).
A system message (subject MARK) is written on the lead: it says the lead was anonymized; a second call is refused (409
already_anonymized) as long as no prospect data was typed again.
Locks: the lead, then its activities in id order, as an activity done and the delete of a lead do.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable
from typing import Any

from sqlalchemy import text as sql

from powererp import database
from powererp.core import clock, tenant
from powererp.core.values import text

from .matching import (
    ANON,
    MAIL_FIELD,
    PHONE_FIELD,
    TEXT_FIELDS,
    Person,
    Scrubber,
    mail_key,
    name_key,
    name_sql,
    phone_key,
    phones_sql,
)

Row = dict[str, Any]
Held = Callable[[Person, int], Person]  # (a person, the id of the lead left out) -> what other live records hold of it
MARK = "lead_anonymized"  # the subject of the system message
MODEL = "crm_leads"  # res_model of the leads' messages and activities
WEB = "web"  # created_by of the leads of the web form (0043): their notes are the prospect's own message

# the prospect columns of crm_leads and their names in the API (what the audit log and the stored answers hold)
PROSPECT = {
    "partner_name": "cPartnerName",
    "contact_name": "cContactName",
    "title": "cTitle",
    "email": "cEmail",
    "phone": "cPhone",
    "mobile": "cMobile",
    "website": "cWebsite",
    "address1": "cAddress1",
    "address2": "cAddress2",
    "city": "cCity",
    "province": "cProvince",
    "zip_code": "cZipCode",
    "country": "cCountry",
    "lang": "cLang",
    "function": "cFunction",
}
EMPTIED = (*PROSPECT, "email_norm", "phone_norm", "contact_uid")
API_EMPTIED = {*PROSPECT.values(), "cEmailNorm", "cPhoneNorm", "cContactUid"}
_EXACT = ("website", "address1", "address2", "zip_code")  # replaced in the texts too, when they are not a mere number
TRACKED_TEXTS = TEXT_FIELDS | API_EMPTIED  # the tracked changes that hold a text: the others are codes and figures
SEARCH_LIMIT = 200
# the fields of an import that name a person, by kind (crm_data/parsing.py FIELDS)
IMPORT_NAME = {"leads": "cContactName", "contacts": "cName", "customers": "cContactName"}
OWN_EVENTS = "(path ~ :own_lead OR (path ~ '^/api(/v1)?/crm/leads/?$' AND record = :own_no) OR path ~ :own_acts "
OWN_EVENTS += "OR (details->'about'->>'cResModel' = 'crm_leads' AND details->'about'->>'iResId' = :own_id))"
CUSTOMER_CONTACT = frozenset({"cContactName", "cContactEmail", "cContactPhone"})


def _like(value: str) -> str:
    return "%" + value.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _own_params(no: int, lead_id: int, activities: str) -> Row:
    return {
        "own_lead": f"^/api(/v1)?/crm/leads/{no}(/|$)",
        "own_no": str(no),
        "own_id": str(lead_id),
        "own_acts": f"^/api(/v1)?/activities/({activities})(/|$)",
    }


def _person(people: Iterable[Row], names: Iterable[str] = ("contact_name", "partner_name")) -> Person:
    """The person of these values (the lead's, and those it had before)."""
    rows = list(people)
    return Person.of(
        [r.get(c) for r in rows for c in names],
        [r.get("email") for r in rows],
        [r.get(c) for r in rows for c in ("phone", "mobile")],
    )


class LeadPersons:
    """The leads of the caller's company, for PrivacyService (which opens the owner's session)."""

    @staticmethod
    def _s() -> Any:
        return database.current()

    def _rows(self, query: str, **params: Any) -> list[Row]:
        return [dict(r) for r in self._s().execute(sql(query), {"c": tenant.company_id(), **params}).mappings()]

    def _run(self, query: str, **params: Any) -> int:
        return int(self._s().execute(sql(query), {"c": tenant.company_id(), **params}).rowcount or 0)

    # ------------------------------------------------------------ reads
    def search(self, q: str) -> list[Row]:
        """The leads whose title, names, e-mail or phone contains q (a phone: whatever its separators): SEARCH_LIMIT
        at most, plus one that tells there are more."""
        digits = re.sub(r"\D", "", q)
        phone = "OR phone_norm LIKE :d " if len(digits) >= 7 else ""
        return self._rows(
            "SELECT * FROM crm_leads WHERE company_id = :c AND (lower(contact_name) LIKE :q OR lower(name) LIKE :q "
            "OR lower(partner_name) LIKE :q OR lower(email) LIKE :q OR lower(phone) LIKE :q OR lower(mobile) LIKE :q "
            f"{phone}) ORDER BY lower(contact_name), no LIMIT {SEARCH_LIMIT + 1}",
            q=_like(q),
            **({"d": "%" + digits[-10:] + "%"} if phone else {}),
        )

    def get(self, no: int, lock: bool = False) -> Row | None:
        """The lead; lock: the lead first, then its activities in id order, as an activity done and the delete of the
        lead (another order is a deadlock)."""
        rows = self._rows(
            "SELECT * FROM crm_leads WHERE company_id = :c AND no = :no" + (" FOR UPDATE" if lock else ""), no=no
        )
        if lock and rows:
            self._rows(
                "SELECT id FROM activities WHERE company_id = :c AND res_model = :m AND res_id = :id "
                "ORDER BY id FOR UPDATE",
                m=MODEL,
                id=rows[0]["id"],
            )
        return rows[0] if rows else None

    @staticmethod
    def identity(r: Row) -> Row:
        """What the lead keeps on the person, the consent included (0039 §7)."""
        out: Row = {"name": r["contact_name"], "company": r["partner_name"], "lead": r["name"]}
        out.update({k: r[k] for k in PROSPECT if k not in ("contact_name", "partner_name")})
        out.update({k: r[k] for k in ("notes", "close_note", "referrer", "external_id", "customer")})
        out.update({"consent": r["consent"], "consent_date": r["consent_date"], "opt_out": r["opt_out"]})
        out.update({"source": r["source"], "created": r["created_at"].isoformat(timespec="seconds")})
        return out

    def anonymized(self, r: Row) -> bool:
        """It was anonymized and no prospect data was typed since."""
        return not any(text(r[c]) for c in EMPTIED) and self._marked(r)

    def _marked(self, r: Row) -> bool:
        return bool(
            self._rows(
                "SELECT 1 FROM record_messages WHERE company_id = :c AND res_model = :m AND res_id = :id "
                "AND kind = 'system' AND subject = :s LIMIT 1",
                m=MODEL,
                id=r["id"],
                s=MARK,
            )
        )

    def documents(self, r: Row) -> list[Row]:
        """Where else the lead's data is kept: {"table", "column", "count", "records"}. column "check": the copies that
        only have the same name, or an import not mapped yet: never changed, to be read by the administrator."""
        out = []
        person = _person([r])
        imported = self._import_rows(r, person)
        views = self._views_to_check(person)
        for table, column, rows in (
            ("record_messages", "lead", self._messages(r)),
            ("activities", "lead", self._activities(r)),
            ("import_rows", "lead", [x for x in imported if x["is"] == "person"]),
            ("import_rows", "quote", [x for x in imported if x["is"] == "quote"]),
            ("import_rows", "check", [x for x in imported if x["is"] == "check"]),
            ("saved_views", "check", views),
        ):
            if rows:
                seen = list(dict.fromkeys(self._label(table, x) for x in rows))[:20]
                out.append({"table": table, "column": column, "count": len(rows), "records": seen})
        quotes = self._rows(
            "SELECT quote_no FROM sales_quotes WHERE company_id = :c AND opportunity = :no ORDER BY id", no=r["no"]
        )
        if quotes:
            found = [q["quote_no"] or "-" for q in quotes][:20]
            out.append({"table": "sales_quotes", "column": "opportunity", "count": len(quotes), "records": found})
        return out

    @staticmethod
    def _label(table: str, x: Row) -> str:
        if table == "saved_views":
            return str(x["name"])
        if table == "import_rows":
            return f"{x['filename']} / {x['row_no']}"
        return f"{x['created_at'].date().isoformat()} {x.get('kind') or x.get('type_code') or ''}".strip()

    def history(self, r: Row) -> list[Row]:
        """The messages and the activities of the lead with their texts, oldest first (the export)."""
        out = [
            {
                "at": m["created_at"].isoformat(timespec="seconds"),
                "kind": m["kind"],
                "author": m["author_user"] or m["author_name"] or m["author_email"],
                "subject": m["subject"],
                "text": m["body_html"],
                "changes": [f"{c['field']}: {c['old_value']} -> {c['new_value']}" for c in self._changes(m["id"])],
            }
            for m in self._messages(r)
        ]
        out += [
            {
                "at": a["created_at"].isoformat(timespec="seconds"),
                "kind": f"activity {a['type_code']} {a['status']}",
                "author": a["created_by"],
                "subject": a["summary"],
                "text": "\n".join(t for t in (a["note_html"], a["location"], a["feedback"]) if t),
                "changes": [],
            }
            for a in self._activities(r)
        ]
        return sorted(out, key=lambda x: str(x["at"]))

    def _messages(self, r: Row) -> list[Row]:
        return self._rows(
            "SELECT * FROM record_messages WHERE company_id = :c AND res_model = :m AND res_id = :id "
            "ORDER BY created_at, id",
            m=MODEL,
            id=r["id"],
        )

    def _changes(self, message_id: int) -> list[Row]:
        return self._rows(
            "SELECT ch.* FROM record_message_changes ch JOIN record_messages m ON m.id = ch.message_id "
            "WHERE m.company_id = :c AND ch.message_id = :id ORDER BY ch.id",
            id=message_id,
        )

    def _activities(self, r: Row) -> list[Row]:
        return self._rows(
            "SELECT * FROM activities WHERE company_id = :c AND res_model = :m AND res_id = :id ORDER BY created_at, id",
            m=MODEL,
            id=r["id"],
        )

    def _events(self, r: Row) -> list[Row]:
        """The audit events of the calls on the lead: its creation, its routes, its activities."""
        where, params = self.own_events(r)
        return self._rows(
            f"SELECT id, details, before, after FROM audit_log WHERE company_id = :c AND {where} ORDER BY id", **params
        )

    def own_events(self, r: Row) -> tuple[str, Row]:
        """The SQL condition of the audit events of the lead, and its parameters (service.py: the person's file)."""
        ids = "|".join(str(a["id"]) for a in self._activities(r)) or "0"
        return OWN_EVENTS, _own_params(int(r["no"]), int(r["id"]), ids)

    def person(self, r: Row) -> Person:
        return _person([r])

    def _import_rows(self, r: Row, person: Person) -> list[Row]:
        """The import rows that hold the person, each with what it is ("is"): "person", theirs: it made or updated this
        lead ("own"), or _holds; "quote", another row that quotes their e-mail or phone; "check", only the same name, the
        same words in another order, or an import whose columns are not mapped yet. Narrowed in SQL, then read through
        the mapping of the import."""
        rows = self._rows(
            "SELECT i.id, i.job_id, i.row_no, i.record_code, i.data, j.filename, j.kind, j.mapping, "
            "j.kind = 'leads' AND i.record_code = :no AS own FROM import_rows i "
            "JOIN import_jobs j ON j.id = i.job_id AND j.company_id = i.company_id, "
            "LATERAL (SELECT lower(i.data::text) AS t OFFSET 0) x WHERE i.company_id = :c "
            "AND i.data <> '{}'::jsonb AND ((j.kind = 'leads' AND i.record_code = :no) OR "
            f"x.t LIKE ANY(CAST(:find AS text[])) OR {phones_sql('x.t')} OR "
            "EXISTS (SELECT 1 FROM jsonb_each_text(i.data) d WHERE "
            "COALESCE(j.mapping->>d.key, '') IN ('cContactName', 'cName', '') AND length(d.value) <= 200 "
            f"AND {name_sql('d.value')} = ANY(CAST(:names AS text[])))) ORDER BY i.id",
            no=str(r["no"]),
            find=[_like(m) for m in person.mails],
            **person.sql_phones,
            names=[*person.names, *person.other_names],
        )
        out = []
        for x in rows:
            free = x["kind"] != "leads" or not x["record_code"]  # else the row of another lead: never emptied
            if x["own"] or (free and self._holds(x, person)):
                x["is"] = "person"
            elif self._mapped(x) and self._cells(x)[2] & person.other_names:
                x["is"] = "check"
            elif self._mapped(x) and self._cleaned(x, person) != x["data"]:
                x["is"] = "quote"
            elif self._to_check(x, person):
                x["is"] = "check"
            else:
                continue
            out.append(x)
        return out

    @staticmethod
    def _mapped(x: Row) -> bool:
        return any((x["mapping"] or {}).values())

    def _to_check(self, x: Row, person: Person) -> bool:
        if self._mapped(x):
            return bool(self._cells(x)[2] & person.names)
        values = list(x["data"].values())
        names = person.names | person.other_names
        return any(name_key(v) in names or phone_key(v) in person.phones for v in values) or any(
            person.strong(v) != v for v in values
        )

    def _remains(self, x: Row, person: Person) -> bool:
        """The row is told after the anonymization (service._left): "check", or a "quote" that may still say who the
        person is: their e-mail or phone was in its own column, or it has their name."""
        mails, phones, names = self._cells(x)
        mine = mails & person.free_mails or phones & person.free_phones or names & person.names
        return x["is"] == "check" or (x["is"] == "quote" and bool(mine))

    @staticmethod
    def _cells(x: Row, only: frozenset[str] | None = None) -> tuple[set[str], set[str], set[str]]:
        """The e-mails, phones and person names of an import row, read through the mapping of its columns (only: these
        fields)."""
        mails, phones, names = set(), set(), set()
        for column, value in (x["data"] or {}).items():
            to = text((x["mapping"] or {}).get(column))
            if only is not None and to not in only:
                continue
            if MAIL_FIELD.search(to):
                mails.add(mail_key(value))
            elif PHONE_FIELD.search(to):
                phones.add(phone_key(value))
            elif to == IMPORT_NAME[x["kind"]]:
                names.add(name_key(value))
        return mails - {""}, phones - {""}, names - {""}

    def _holds(self, x: Row, person: Person) -> bool:
        """The row is this person's: its mapped e-mail or phone is theirs, without another name (Person.is_in); of a
        customers' import, its contact."""
        return person.is_in(*self._cells(x, CUSTOMER_CONTACT if x["kind"] == "customers" else None))

    def _cleaned(self, x: Row, person: Person) -> Row:
        """What is left of an import row: nothing when it is this person's (of a customers' import, a business: its
        contact emptied); in any other cell, their e-mail and phone only."""
        mine = self._holds(x, person) and (x["kind"] != "leads" or not x["record_code"])
        if mine and x["kind"] != "customers":
            return {}
        out = {}
        for column, value in x["data"].items():
            to = text((x["mapping"] or {}).get(column))
            if mine and to in CUSTOMER_CONTACT:
                out[column] = ""
            elif MAIL_FIELD.search(to) or PHONE_FIELD.search(to):  # emptied: the import refuses another text there
                own = mail_key(value) in person.free_mails or phone_key(value) in person.free_phones
                out[column] = "" if own else value
            else:
                out[column] = person.strong(value) if to in TEXT_FIELDS else person.mails_out(value)
        return out

    # ------------------------------------------------------------ anonymize
    def anonymize(self, r: Row, me: str, held: Held) -> tuple[int, Person, dict[str, list[int]]]:
        """Anonymize the lead read locked. (the records changed, the person as it may be replaced in the company's
        other copies: without what another live record holds, the ids of the rows to check by table)."""
        acts = self._activities(r)
        events = self._events(r)
        people = [r, *self._older(events)]
        # the customer's name is a business's: kept when there is a customer
        named = ["contact_name", *([] if r["customer"] else ["partner_name"])]
        person = _person(people, named)
        others = person.without(held(person, int(r["id"])))
        contacts, names = ([p.get(c) for p in people for c in cols] for cols in (("contact_name",), named))
        if not (text(r["contact_name"]) or text(r["partner_name"]) or self._marked(r)):
            contacts.append(r["name"])  # the title is the only name the lead has: replaced, also where it is repeated
            names.append(r["name"])
        exact = [
            v for p in people for c in _EXACT if len(v := text(p.get(c)).strip()) >= 5 and re.search(r"[^\W\d]", v)
        ]
        scrub = Scrubber(
            names, contacts, person, exact, {*API_EMPTIED, *(["cNotes"] if r["created_by"] == WEB else [])}
        )
        changed = self._messages_of(r, scrub, person) + self._activities_of(acts, scrub)
        imported = self._import_rows(r, others)
        check = {
            "import_rows": [x["id"] for x in imported if self._remains(x, others)],
            "saved_views": [v["id"] for v in self._views_to_check(others)],
        }
        changed += self._copies(r, others, scrub, [a["id"] for a in acts], imported)
        changed += self._audit(events, scrub)
        changed += self._lead(r, scrub)
        self._run(
            "INSERT INTO record_messages (company_id, res_model, res_id, kind, subject, body_html, author_user, "
            "created_at) VALUES (:c, :m, :id, 'system', :s, :b, :u, :at)",
            m=MODEL,
            id=r["id"],
            s=MARK,
            b=ANON,
            u=me,
            at=clock.utcnow(),
        )
        return changed, others, check

    @staticmethod
    def _older(events: list[Row]) -> list[Row]:
        """The prospect data the lead had before, from what the audit log kept of its changes."""
        out = []
        for e in events:
            sent = (e["details"] or {}).get("sent")
            if isinstance(sent, dict):
                out.append({c: text(sent.get(f)) for c, f in PROSPECT.items() if text(sent.get(f)) != ANON})
        return out

    def _lead(self, r: Row, scrub: Scrubber) -> int:
        notes = ANON if r["notes"] and r["created_by"] == WEB else scrub.free(r["notes"])
        external = r["external_id"] if scrub.free(r["external_id"]) == r["external_id"] else ""  # unique: never ANON
        emptied = ", ".join(f"\"{c}\" = ''" for c in EMPTIED)
        # iVersion goes up, so that a form opened before cannot write the data back (0045 C9)
        return self._run(
            f"UPDATE crm_leads SET version = version + 1, {emptied}, "
            "name = :name, notes = :notes, close_note = :close, referrer = :ref, "
            "external_id = :ext, opt_out = true WHERE company_id = :c AND id = :id",
            id=r["id"],
            name=scrub.free(r["name"]) or ANON,
            notes=notes,
            close=scrub.free(r["close_note"]),
            ref=scrub.free(r["referrer"]),
            ext=external,
        )

    def _messages_of(self, r: Row, scrub: Scrubber, person: Person) -> int:
        n = 0
        for m in self._messages(r):
            new = {
                # the subject of an activity done is the code of its type
                "subject": m["subject"] if m["kind"] == "activity_done" else scrub.free(m["subject"]),
                "body_html": scrub.free(m["body_html"]),
                "author_name": scrub.free(m["author_name"]),
                "author_email": scrub.free(m["author_email"]),
            }
            if m["kind"] == "email_in":
                if mail_key(m["author_email"]) in person.mails:  # what the person wrote
                    new.update({"subject": ANON, "body_html": ANON})
                new.update({"author_name": ANON, "author_email": ""})
            if any(new[k] != m[k] for k in new):
                n += self._run(
                    "UPDATE record_messages SET subject = :subject, body_html = :body_html, author_name = :author_name, "
                    "author_email = :author_email WHERE company_id = :c AND id = :id",
                    id=m["id"],
                    **new,
                )
            for ch in self._changes(m["id"]):
                if ch["field"] not in TRACKED_TEXTS:
                    continue  # a code, a figure or a user name
                old, now = (
                    (ANON if v else v) if ch["field"] in scrub.whole else scrub.free(v)
                    for v in (ch["old_value"], ch["new_value"])
                )
                if (old, now) != (ch["old_value"], ch["new_value"]):
                    n += self._run(
                        "UPDATE record_message_changes SET old_value = :o, new_value = :n WHERE id = :id AND message_id "
                        "IN (SELECT id FROM record_messages WHERE company_id = :c)",
                        id=ch["id"],
                        o=old,
                        n=now,
                    )
        return n

    def _activities_of(self, acts: list[Row], scrub: Scrubber) -> int:
        n = 0
        for a in acts:
            new = {k: scrub.free(a[k]) for k in ("summary", "note_html", "location", "feedback")}
            if any(new[k] != a[k] for k in new):
                n += self._run(
                    "UPDATE activities SET summary = :summary, note_html = :note_html, location = :location, "
                    "feedback = :feedback WHERE company_id = :c AND id = :id",
                    id=a["id"],
                    **new,
                )
        return n

    def _copies(self, r: Row, others: Person, scrub: Scrubber, activity_ids: list[int], imported: list[Row]) -> int:
        """The copies of the lead's data outside its record (see the top)."""
        n = 0
        rows = [x for x in imported if x["is"] != "check"]
        jobs = sorted({str(x["job_id"]) for x in rows})
        kept: dict[str, Row] = {j: {} for j in jobs}  # job -> row number -> what is left of it
        for x in rows:
            kept[str(x["job_id"])][x["row_no"]] = left = {} if x["own"] else self._cleaned(x, others)
            n += self._run(
                "UPDATE import_rows SET data = CAST(:d AS jsonb), external_id = CASE WHEN CAST(:all AS boolean) "
                "THEN '' ELSE external_id END WHERE company_id = :c AND id = :id",
                d=json.dumps(left, ensure_ascii=False),
                all=not left,
                id=x["id"],
            )
        n += self._run(  # a file sent as JSON: the start of its content (base64) is in the audit log
            "UPDATE audit_log SET details = jsonb_set(details, '{sent,cContent}', to_jsonb(CAST(:n AS text))) "
            "WHERE company_id = :c AND path ~ '^/api(/v1)?/imports/?$' AND record = ANY(CAST(:jobs AS text[])) "
            "AND details->'sent'->>'cContent' <> :n",
            n=ANON,
            jobs=jobs,
        )
        n += self._run(
            "UPDATE crm_web_submissions SET ip_hash = '', idem_key = 'anon:' || id::text "
            "WHERE company_id = :c AND lead_id = :id AND idem_key NOT LIKE 'anon:%'",
            id=r["id"],
        )
        n += self._run(
            "DELETE FROM crm_duplicate_candidates WHERE company_id = :c AND kind = 'lead' "
            "AND (record_a = :id OR record_b = :id)",
            id=r["id"],
        )
        about = {"m": MODEL, "rid": str(r["id"])}
        n += self._json(
            "outbox_events", "payload", "payload->>'resModel' = :m AND payload->>'resId' = :rid", scrub, about
        )
        # an answer of the lead's routes: the lead, one of its activities ({"activity", "next"} when done), a note
        notes = [m["id"] for m in self._messages(r)]
        n += self._json(
            "idempotency_keys",
            "response",
            "((response->>'iNo' = :no AND response->>'cEmailNorm' IS NOT NULL) "
            "OR (response->>'cResModel' = :m AND response->>'iResId' = :rid) "
            "OR response->'activity'->>'id' = ANY(CAST(:acts AS text[])) "
            "OR (response->>'cBody' IS NOT NULL AND response->>'id' = ANY(CAST(:notes AS text[]))))",
            scrub,
            {
                **about,
                "no": str(r["no"]),
                "acts": [str(i) for i in activity_ids],
                "notes": [str(i) for i in notes],
            },
        )
        n += self._answers_of_imports(kept)
        return n + self._views(others)

    def _answers_of_imports(self, kept: dict[str, Row]) -> int:
        """The rows emptied, in the answers kept of their import: the other rows of the answer stay."""
        n = 0
        rows = self._rows(
            "SELECT id, response FROM idempotency_keys WHERE company_id = :c AND response->'rows'->'items' IS NOT NULL "
            "AND response->>'id' = ANY(CAST(:jobs AS text[]))",
            jobs=list(kept),
        )
        for x in rows:
            left, hit = kept[str(x["response"]["id"])], False
            for item in x["response"]["rows"]["items"]:
                if item.get("iRow") in left:
                    item["data"], hit = left[item["iRow"]], True
                    item["cExternalId"] = item.get("cExternalId", "") if item["data"] else ""
            n += self._save("idempotency_keys", "response", x["id"], x["response"]) if hit else 0
        return n

    def _view_rows(self) -> list[Row]:
        """The saved views that search a text (filters.q); the other filters are codes and user names."""
        return self._rows("SELECT id, name, filters FROM saved_views WHERE company_id = :c AND filters->>'q' <> ''")

    def _views_to_check(self, person: Person) -> list[Row]:
        names = person.names | person.other_names
        return [v for v in self._view_rows() if name_key(v["filters"]["q"]) in names]

    def _views(self, others: Person) -> int:
        """The e-mail or phone searched by a saved view; a name stays (the file lists it, "to check")."""
        n = 0
        for x in self._view_rows():
            q = text(x["filters"]["q"])
            new = ANON if phone_key(q) in others.free_phones else others.strong(q)
            if new != q:
                n += self._save("saved_views", "filters", x["id"], {**x["filters"], "q": new})
        return n

    def _save(self, table: str, column: str, rid: int, doc: Any) -> int:
        return self._run(
            f"UPDATE {table} SET {column} = CAST(:d AS jsonb) WHERE company_id = :c AND id = :id",
            d=json.dumps(doc, ensure_ascii=False),
            id=rid,
        )

    def _json(self, table: str, column: str, where: str, scrub: Scrubber, params: Row) -> int:
        n = 0
        rows = self._rows(f"SELECT id, {column} AS doc FROM {table} WHERE company_id = :c AND {where}", **params)
        for x in rows:
            new = scrub.json(x["doc"])
            if new != x["doc"]:
                n += self._save(table, column, x["id"], new)
        return n

    def _audit(self, events: list[Row], scrub: Scrubber) -> int:
        n = 0
        for e in events:
            for column in ("details", "before", "after"):
                new = scrub.json(e[column])
                if new != e[column]:
                    n += self._save("audit_log", column, e["id"], new)
        return n
