"""How a person's name, e-mail and phones are recognized in what the ERP kept (docs/decisions/0045): pure functions.

- The e-mail and the phone (normalized) are strong identifiers: they may be matched in any copy of the company, as long
  as no other live record holds them (service._held).
- A name is an ordinary word ("Marc", "Sales", "Will"): it is replaced only in the record's own texts (Scrubber.free),
  and in a field known to hold a person of a copy that also carries this person's e-mail or phone, or that is an event
  of the record (Person.scrub). Never in a path, a record, a code or a user name.
- The person's file holds only their data (Person.extract): never the text or the record around their e-mail.
- When in doubt the text stays: losing somebody else's data is worse than an occurrence left, which the administrator
  can still remove by hand (the help page says it).
"""

from __future__ import annotations

import html
import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from functools import cached_property
from itertools import permutations
from typing import Any

from powererp.core.values import text
from powererp.modules.sales.normalize import EXTENSION, normalize_phone

Row = dict[str, Any]
ANON = "Anonymized"

# the keys of a JSON (the audit log, a stored answer) by what they hold
_USER = re.compile(r"user|salesperson|leader|assign|owner|actor|author|by$", re.I)
MAIL_FIELD = re.compile(r"mail", re.I)
PHONE_FIELD = re.compile(r"phone|mobile|fax", re.I)
PERSON_FIELDS = frozenset({"cContactName", "cPartnerName", "cContact", "cManager"})
PERSON_LISTS = frozenset({"contacts"})  # their cName is a person's (a customer's own cName is a business)
USER_VALUES = frozenset({"name", "email"})  # of a user of the ERP, in an event of their own record
TEXT_FIELDS = frozenset(
    {"cName", "cNotes", "cBody", "cSubject", "cSummary", "cNote", "cLocation", "cFeedback", "cCloseNote"}
    | {"cReferredBy", "cExternalId", "summary"}
)


def user_field(key: str) -> bool:
    """The key holds a user name ("cReferredBy" is a text, "cUserEmail" an e-mail)."""
    return key not in TEXT_FIELDS and bool(_USER.search(key)) and not MAIL_FIELD.search(key)


# ---------------------------------------------------------------- normal forms
_TAG = re.compile(  # the tags of an HTML body: never matched as a name; "<zoe@x.example>" is a text
    r"</?(?:a|b|br|i|u|p|s|div|span|em|strong|ul|ol|li|h[1-6]|table|thead|tbody|tr|td|th|img|hr|font|pre|code|"
    r"blockquote|small|sub|sup)(?:\s[^<>]*)?/?>",
    re.I,
)
_TOKEN = re.compile(
    rf"(?P<tag>{_TAG.pattern})|(?P<entity>&(?:#\d{{1,7}}|#x[0-9a-f]{{1,6}}|\w{{2,31}});)|.", re.I | re.S
)
_BREAK = re.compile(r"</?(?:br|p|div|li|ul|ol|h[1-6]|table|tr|td|th|hr|pre|blockquote)\b", re.I)
_APOSTROPHES = frozenset("'\u2018\u2019\u201b\u02bc\u02b9\u2032\u00b4`\uff07")
_DASHES = frozenset("-\u2010\u2011\u2012\u2013\u2014\u2015\u2212\ufe63\uff0d")
_NOTHING = frozenset("\u00ad\u200b\u200c\u200d\u2060\ufeff")


def _plain(ch: str) -> str:
    """One character without its accent; the typographic apostrophes, dashes and spaces as the plain ones."""
    if ch in _APOSTROPHES:
        return "'"
    if ch in _DASHES:
        return "-"
    if ch.isspace():
        return " "
    if ch in _NOTHING or unicodedata.combining(ch):
        return ""
    return "".join(c for c in unicodedata.normalize("NFD", ch) if not unicodedata.combining(c))


def plain(value: Any) -> str:
    """The value without accents nor typographic characters (the case is kept)."""
    return "".join(_plain(ch) for ch in text(value))


def name_key(value: Any) -> str:
    """A name compared with another: plain, lower case, without apostrophes, a hyphen as a space (name_sql)."""
    return " ".join(plain(value).lower().replace("'", "").replace("-", " ").split())


# the characters as name_key changes them; the last ones of the first text are removed
_ACCENTS = ("àâäáãåçéèêëíìîïñóòôöõúùûüýÿ-\u00a0’''", "aaaaaaceeeeiiiinooooouuuuyy  ")


def other_orders(name: str) -> set[str]:
    """The same words of a name_key() in another order ("roy anne", "roy, anne"; more than 4 words: only moved from
    the start to the end). Perhaps the person, perhaps another one."""
    words = name.split()
    turns = [(words[i:], words[:i]) for i in range(1, len(words))]
    out = {f"{' '.join(a)}{comma} {' '.join(b)}" for a, b in turns for comma in ("", ",")}
    if len(words) <= 4:
        out |= {" ".join(p) for p in permutations(words)}
    return out - {name}


def name_sql(column: str) -> str:
    """name_key() of a column in SQL (the usual accents)."""
    return f"trim(translate(lower({column}), '{_ACCENTS[0]}', '{_ACCENTS[1]}'))"


def phone_sql(column: str) -> str:
    """normalize_phone() of a column in SQL (phone_key() without its minimum length)."""
    extension = EXTENSION.pattern.replace("(?:", "(")  # ":extension" would be a parameter of the query
    number = rf"regexp_replace(regexp_replace({column}, '{extension}', '', 'i'), '\D', '', 'g')"
    whole = rf"regexp_replace({column}, '\D', '', 'g')"
    return f"right(CASE WHEN length({number}) >= 7 THEN {number} ELSE {whole} END, 10)"


# in a JSON as text: what may be between two digits of a phone (anything but a digit or the end of the value)
_GAP = r"""(?:[^0-9"]|\\"|\\u00[01][0-9a-f])*"""


def phones_near(phones: Iterable[str]) -> list[str]:
    """Each phone as a LIKE pattern, its digits in order: a fast first filter for a slower expression."""
    return [f"%{'%'.join(p)}%" for p in phones]


def phones_sql(column: str) -> str:
    """The SQL condition of a JSON as text that may hold one of the phones (Person.sql_phones), in any form that
    phone_key() or a text recognizes: never narrower than them, the caller reads the row."""
    return (
        "EXISTS (SELECT 1 FROM unnest(CAST(:near AS text[]), CAST(:digits AS text[])) AS phone(near, digits) "
        f"WHERE {column} LIKE phone.near AND {column} ~ phone.digits)"
    )


def mail_key(value: Any) -> str:
    out = text(value).strip().lower()
    return out if "@" in out else ""


def phone_key(value: Any) -> str:
    """The last 10 digits of a phone without its extension, as the leads' phone_norm (0041, 0045 C11: one rule);
    "" under 7 digits."""
    number = normalize_phone(value)
    return number if len(number) >= 7 else ""


class _Folded:
    """A text or an HTML body in plain characters, each with its place in the original: a tag is a space (a line
    break) or nothing, an entity is its character."""

    def __init__(self, source: str) -> None:
        self.source = source
        out: list[str] = []
        self.starts: list[int] = []
        self.ends: list[int] = []
        for m in _TOKEN.finditer(source):
            if m["tag"]:
                chars = " " if _BREAK.match(m[0]) else ""
            else:
                chars = "".join(_plain(c) for c in (html.unescape(m[0]) if m["entity"] else m[0]))
                if not chars and self.ends and out[-1] != " ":  # a combining accent belongs to the letter before
                    self.ends[-1] = m.end()
            out += chars
            self.starts += [m.start()] * len(chars)
            self.ends += [m.end()] * len(chars)
        self.text = "".join(out)

    def sub(self, pattern: re.Pattern[str]) -> str:
        """The original with every match replaced; the tags inside a match are kept."""
        done, at = [], 0
        for m in pattern.finditer(self.text):
            a, b = self.starts[m.start()], self.ends[m.end() - 1]
            if m.end() > m.start() and a >= at:
                done += [self.source[at:a], ANON, *(t[0] for t in _TAG.finditer(self.source[a:b]))]
                at = b
        return "".join([*done, self.source[at:]])


# ---------------------------------------------------------------- the patterns
# . - @ and ' between two letters are inside the word ("marc" is not in "marc.tremblay" nor "Jean-Marc"); "Marc." and
# "Marc's" end it. Before a full name, a French elision too ("l'offre d'Anne Roy").
_BEFORE = r"(?<!\w)(?<!\w[.\-@'])(?<!@)"
_ELISION = r"(?:(?<=\b[dljmtscnDLJMTSCN]')|(?<=\b[Qq]u')|(?<!\w)(?<!\w[.\-@']))(?<!@)"
_AFTER = r"(?!\w)(?![.\-@]\w)(?!'(?!s(?!\w))\w)"


def _literal(value: str) -> str:
    """The plain value as a pattern: any spaces, the apostrophe and the hyphen optional ("D'Astous", "Dastous")."""
    out = []
    for word in value.split():
        body, after = "", False
        for ch in word:
            if ch == "'":
                body, after = body + "'?", True
            else:
                either = f"[{ch.lower()}{ch.upper()}]" if after and ch.isalpha() and ch.isascii() else re.escape(ch)
                body, after = body + ("[- ]?" if ch == "-" else either), False
        out.append(body)
    return r"\s+".join(out)


def _mail_pattern(value: str) -> str:
    return r"(?<![\w.+\-])" + re.escape(plain(value)) + r"(?![\w@])(?![.\-]\w)"


def _phone_pattern(digits: str, local: bool) -> str:
    any_separator = r"[\s().\-/]*"
    out = r"(?<!\d)(?:\+?1[\s().\-/]*)?\(?" + any_separator.join(digits) + r"(?!\d)"
    if local and len(digits) == 10:  # without its area code; "450 555-7133" is another number
        near = r"(?<!\d)(?<!\d[\s().\-/])(?<!\d[\s().\-/]{2})"
        out += rf"|{near}{digits[3:6]}[\s.\-/]?{digits[6:]}(?![\-/.]?\d)"
    return out


def _any(patterns: Iterable[str], flags: int = 0) -> re.Pattern[str] | None:
    found = sorted(set(patterns), key=len, reverse=True)
    return re.compile("|".join(found), flags) if found else None


def word_sql(value: str) -> str:
    """The value as a whole word in a PostgreSQL regular expression, with the same limits as above."""
    literal = "".join("\\" + ch if not ch.isalnum() else ch for ch in value)
    return rf"(?<!\w)(?<!\w[.\-@'])(?<!@){literal}(?!\w)(?![.\-@']\w)"


# ---------------------------------------------------------------- a person
@dataclass(frozen=True)
class Person:
    """The values that name a person. names: name_key(); mails: mail_key(); phones: phone_key(); username: lower case
    (a user of the ERP). Replaced by `new`. held: the ones another live record has too (without)."""

    names: frozenset[str] = field(default_factory=frozenset)
    mails: frozenset[str] = field(default_factory=frozenset)
    phones: frozenset[str] = field(default_factory=frozenset)
    username: str = ""
    new: str = ANON
    held: Person | None = None

    @classmethod
    def of(cls, names: Iterable[Any], mails: Iterable[Any], phones: Iterable[Any], **kw: Any) -> Person:
        return cls(
            frozenset(k for v in names if len(k := name_key(v)) >= 2 and k != ANON.lower()),
            frozenset(k for v in mails if (k := mail_key(v))),
            frozenset(k for v in phones if (k := phone_key(v))),
            **kw,
        )

    def without(self, held: Person) -> Person:
        """This person outside their own record: what the other live records hold (`held`) stays in the copies."""
        return replace(self, held=held)

    def _free(self, what: str) -> frozenset[str]:
        mine: frozenset[str] = getattr(self, what)
        return mine - getattr(self.held, what) if self.held is not None else mine

    @cached_property
    def free_names(self) -> frozenset[str]:
        return self._free("names")

    @cached_property
    def free_mails(self) -> frozenset[str]:
        return self._free("mails")

    @cached_property
    def free_phones(self) -> frozenset[str]:
        return self._free("phones")

    # built once for a person: a log has thousands of texts
    @cached_property
    def _mail_re(self) -> re.Pattern[str] | None:
        return _any((_mail_pattern(m) for m in self.free_mails), re.I)

    @cached_property
    def _phone_re(self) -> re.Pattern[str] | None:
        return _any(_phone_pattern(p, local=False) for p in self.free_phones)

    @cached_property
    def _alone(self) -> Person:
        """This person without what others hold."""
        return replace(self, held=None)

    @cached_property
    def sql_phones(self) -> dict[str, list[str]]:
        """The parameters of phones_sql()."""
        phones = sorted(self.phones)
        return {"near": phones_near(phones), "digits": [_GAP.join(p) for p in phones]}

    @cached_property
    def other_names(self) -> frozenset[str]:
        """The names with their words in another order: never replaced, to be checked by the administrator."""
        return frozenset(o for n in self.names for o in other_orders(n)) - self.names

    def __bool__(self) -> bool:
        return bool(self.names or self.mails or self.phones or self.username)

    def is_in(self, mails: set[str], phones: set[str], names: set[str]) -> bool:
        """The e-mails, phones and names written together (a row of an import, an object of a JSON) are this person's:
        their e-mail; or their phone, with their name or without an e-mail. Never with another name only (two persons
        share an e-mail or a phone), nor when another record holds the e-mail: it may be a copy of that one."""
        if names and not names & self.names:
            return False
        if mails & self.free_mails:
            return True
        if mails & self.mails:
            return False
        return bool(phones & self.free_phones) and (bool(names) or not mails)

    # ------------------------------------------------------------ in a JSON
    def _of(self, row: Mapping[str, Any], own: bool, inside: str) -> tuple[bool, Person]:
        """(whether this object of a JSON is the person's, the values that may be replaced in it). own: an event of
        their own record, where the object that names them is theirs unless another e-mail or phone is with the name;
        what another record holds is then replaced too, in that object only."""
        texts = {k: v for k, v in row.items() if isinstance(v, str)}
        mails = {m for k, v in texts.items() if MAIL_FIELD.search(k) and (m := mail_key(v))}
        phones = {p for k, v in texts.items() if PHONE_FIELD.search(k) and (p := phone_key(v))}
        names = {name_key(v) for k, v in texts.items() if v and self._names_person(k, row, inside)}
        named = bool(names & self.names) and mails <= self.mails and phones <= self.phones
        user = bool(self.username) and any(self._is_user(k, v) for k, v in texts.items())
        if own and (user or named):
            return True, self._alone
        return user or self.is_in(mails, phones, names), self

    def scrub(self, value: Any, own: bool = False, _list: str = "") -> tuple[Any, bool]:
        """(the JSON with this person replaced, whether there was something). own: see _of."""
        if isinstance(value, list):
            pairs = [self.scrub(v, own, _list) for v in value]
            return [p[0] for p in pairs], any(p[1] for p in pairs)
        if isinstance(value, str):
            out = self._mails(value)
            return out, out != value
        if not isinstance(value, dict):
            return value, False
        here, who = self._of(value, own, _list)
        user = self._is_record(value, own, _list)
        out_row, hit = {}, False
        for k, v in value.items():
            if not isinstance(v, str):
                out_row[k], h = self.scrub(v, own, k)
            elif user and k in USER_VALUES:  # also a name or an e-mail they had before
                out_row[k], h = self.new if v else v, bool(v) and v != self.new
            else:
                new = who._field(k, v, here, self._names_person(k, value, _list), here or self._with_name(value, _list))
                out_row[k], h = new, new != v
            hit = hit or h
        return out_row, hit

    def _is_record(self, row: Mapping[str, Any], own: bool, inside: str) -> bool:
        """The object is the record of the user: it has their user name, or it is what an event of their own record
        sent (a change may send only some fields: {"name", "lang"})."""
        if not self.username:
            return False
        return (own and inside in ("", "sent")) or text(row.get("username")).strip().lower() == self.username

    def _with_name(self, row: Mapping[str, Any], inside: str) -> bool:
        return any(
            isinstance(v, str) and name_key(v) in self.names and self._names_person(k, row, inside)
            for k, v in row.items()
        )

    def _field(self, key: str, value: str, here: bool, names: bool, phone: bool) -> str:
        """A text of an object without this person. here: the object is theirs; names: the key holds a person's name;
        phone: the phone may be theirs (a phone alone is shared)."""
        if user_field(key):
            return self.new if self._is_user(key, value) else value
        if names:
            return self.new if here and name_key(value) in self.names else value
        if PHONE_FIELD.search(key):
            return self.new if phone and phone_key(value) in self.free_phones else value
        return self._phones(self._mails(value)) if key in TEXT_FIELDS else self._mails(value)

    def extract(self, value: Any, own: bool = False, _list: str = "") -> Any:
        """What a JSON says of this person (the file given to them), None when nothing: the objects that are theirs,
        whole when they carry their name; elsewhere only their e-mail and phone, never the text around them."""
        if isinstance(value, list):
            return [x for v in value if (x := self.extract(v, own, _list)) is not None] or None
        if isinstance(value, str):
            return self._quoted(value, False)
        if not isinstance(value, dict):
            return None
        here, who = self._of(value, own, _list)
        whole = here and self._with_name(value, _list)
        phone = here or self._with_name(value, _list)
        out = {}
        for k, v in value.items():
            if not isinstance(v, str):
                found = v if whole and not isinstance(v, dict | list) else self.extract(v, own, k)
            elif whole:
                found = v
            elif user_field(k) or self._names_person(k, value, _list):
                found = None
            elif PHONE_FIELD.search(k):
                found = v if phone and phone_key(v) in who.free_phones else None
            else:
                found = who._quoted(v, k in TEXT_FIELDS)
            if found is not None:
                out[k] = found
        return out or None

    def _quoted(self, value: str, phones: bool) -> str | None:
        """The e-mail and phone of the person quoted in a text."""
        found = self._mail_re.findall(value) if self._mail_re else []
        pattern = self._phone_re if phones else None
        return ", ".join(found + (pattern.findall(value) if pattern else [])) or None

    def _is_user(self, key: str, value: str) -> bool:
        return bool(self.username and user_field(key) and value.strip().lower() == self.username)

    @staticmethod
    def _names_person(key: str, row: Mapping[str, Any], inside: str) -> bool:
        return (
            key in PERSON_FIELDS or (key == "cName" and inside in PERSON_LISTS) or (key == "name" and "username" in row)
        )

    def _mails(self, value: str) -> str:
        pattern = self._mail_re if "@" in value else None
        return re.sub(pattern, self.new, value) if pattern else value

    def _phones(self, value: str) -> str:
        pattern = self._phone_re
        return re.sub(pattern, self.new, value) if pattern else value

    def mails_out(self, value: Any) -> str:
        """A cell that may be a code: the e-mail only."""
        return self._mails(text(value))

    def strong(self, value: Any) -> str:
        """A text of another record: the e-mail and the phone only."""
        return self._phones(self._mails(text(value)))


class Scrubber:
    """Replaces the person's data in the record's own texts, plain or HTML: the full name (also "Last, First"), the
    e-mail, the phone (also without its area code), the address and the website whatever the case, the accents, the
    apostrophes and the separators; one word (each word of the name, a one-word name) only written with its capital, so
    that "he will call" stays for Will."""

    def __init__(
        self,
        names: Iterable[Any],
        contacts: Iterable[Any],
        person: Person,
        exact: Iterable[Any] = (),
        whole: Iterable[str] = (),
    ) -> None:
        """names: the names replaced (contacts, company...); contacts: those of persons, whose words are replaced too;
        exact: other values (address...); whole: the keys of a JSON replaced whole."""
        self.whole = frozenset(whole)
        full, words = set(), set()
        for value in names:
            parts = plain(value).split()
            if len(parts) > 1:
                full.add(" ".join(parts))
            elif parts and len(parts[0]) >= 2:
                words |= self._cases(parts[0], parts[0])
        for value in contacts:
            parts = plain(value).split()
            if len(parts) > 1:
                last, first = parts[-1], " ".join(parts[:-1])
                full |= {f"{last} {first}", f"{last}, {first}"}
                for w in (p.strip(".,;()") for p in parts):
                    if len(w) >= 3:
                        words |= self._cases(w, " ".join(parts)) | (
                            {w.upper()} if len(w) >= 4 and w[0].isupper() else set()
                        )
        full |= {" ".join(plain(v).split()) for v in exact}
        self._mail = _any((_mail_pattern(m) for m in person.mails), re.I)
        self._full = _any(
            [
                *(_mail_pattern(m) for m in person.mails),
                *(_ELISION + _literal(v) + _AFTER for v in full if v),
                *(_phone_pattern(p, local=True) for p in person.phones),
            ],
            re.I,
        )
        self._words = _any(_BEFORE + _literal(w) + _AFTER for w in words)

    @staticmethod
    def _cases(word: str, name: str) -> set[str]:
        """How the word is written as a name: as typed when it has a capital; a name typed all in capitals, or all in
        small letters, also with only the first one ("will" itself is never searched)."""
        capital = word[:1].upper() + word[1:].lower()
        if name == name.lower():
            return {capital} if len(word) >= 4 or word == name else set()
        if not word[:1].isupper():
            return set()  # "de", "la"
        return {word, capital} if name == name.upper() and len(word) >= 3 else {word}

    def free(self, value: Any) -> str:
        """A text somebody typed, or its HTML."""
        out = text(value)
        if self._full is not None and out:
            full = self._full
            out = _TAG.sub(  # a link to the person: the tag without its attributes
                lambda m: re.sub(r"\s.*(?=>)", "", m[0], flags=re.S) if full.search(plain(m[0])) else m[0], out
            )
            out = _Folded(out).sub(full)
        return _Folded(out).sub(self._words) if self._words is not None and out else out

    def json(self, value: Any, key: str = "") -> Any:
        """A JSON kept of the record (what was sent, an answer): its person's fields replaced, its texts scrubbed; the
        codes, the user names and the figures as they are (the e-mail only)."""
        if isinstance(value, dict):
            return {k: (ANON if x else x) if k in self.whole else self.json(x, k) for k, x in value.items()}
        if isinstance(value, list):
            return [self.json(x, key) for x in value]
        if not isinstance(value, str) or user_field(key):
            return value
        if key in TEXT_FIELDS:
            return self.free(value)
        return self._mail.sub(ANON, value) if self._mail is not None else value
