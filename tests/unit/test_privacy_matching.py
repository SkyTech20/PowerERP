"""How a person is recognized in a text or a JSON (powererp/modules/privacy/matching.py, docs/decisions/0045)."""

import pytest

from powererp.modules.privacy.matching import Person, Scrubber, mail_key, name_key, other_orders, phone_key


def _scrub(name, body, **kw):
    person = Person.of([name], [kw.get("mail", "")], [kw.get("phone", "")])
    return Scrubber([name], [name], person).free(body).replace("Anonymized", "*")


@pytest.mark.parametrize(
    ("name", "body", "expected"),
    [
        ("Will", "he will call; Will. WILL", "he will call; *. WILL"),
        ("will", "he will call; Will", "he will call; *"),
        ("Li", "Li's offer, LI, Lithium", "*'s offer, LI, Lithium"),
        ("Br", "one<br>two <BR/>Br", "one<br>two <BR/>*"),
        ("Amp", "a &amp; b", "a &amp; b"),
        ("Marc", "marc.other@x.example Jean-Marc Marc_1 @Marc d'Marc Marc-Andre", None),
        ("Marc Tremblay", "MARC  TREMBLAY; Tremblay, Marc; Marc; marc; Tremblay-Roy; MARC", "*; *; *; marc; Tremblay-Roy; *"),
        ("Jean de La Tour", "La maison de Jean", "La maison de *"),
        ("Anne Roy", "l'offre d'Anne Roy", "l'offre d'*"),
        ("Zoé D'Astous", "Zo&eacute; D&#x27;Astous", "*"),
        ("Zoé D'Astous", "<b>Zoé</b> <i>D’Astous</i>", "<b>*</b><i></i>"),
    ],
)  # fmt: skip
def test_a_name_in_a_text(name, body, expected):
    assert _scrub(name, body) == (body if expected is None else expected)


def test_a_phone_and_an_email_in_a_text():
    kw = {"phone": "+1 514-555-7133 ext 4", "mail": "Zed@Q.example"}
    for same in ("5145557133", "(514)555–7133", "1 514 555 71 33", "555-7133", "zed@q.example", "<zed@q.example>"):
        assert "*" in _scrub("X Y", same, **kw), same
    for other in ("4505557133", "450-555-7133", "51455571330", "555-7133-2", "a.zed@q.example", "zed@q.example.com"):
        assert _scrub("X Y", other, **kw) == other


def test_the_keys_compared():
    assert name_key(" ZOE\u0301  D\u2019Astous-Roy ") == "zoe dastous roy"
    assert (mail_key(" A@B.c "), mail_key("nobody")) == ("a@b.c", "")
    assert (phone_key("+1 (514) 555-0101 poste 22"), phone_key("12345")) == ("5145550101", "")
    # an extension is at the end only: "x" and "ext" may be in a word before the number
    for v in ("Fax 514 555-0101", "#514 555-0101 x3", "Exterior: 514 555 0101 ext. 22"):
        assert phone_key(v) == "5145550101", v


def test_the_words_of_a_name_in_another_order():
    assert other_orders("marc") == set()
    assert other_orders("anne roy") == {"roy anne", "roy, anne"}
    three = other_orders("jean marc roy")
    assert {"roy jean marc", "roy, jean marc", "marc roy, jean", "marc jean roy"} <= three and len(three) == 7
    assert len(other_orders("a b c d e f")) == 10  # a long name: no explosion
    p = Person.of(["Anne Roy", "Roy Anne"], [], [])
    assert p.other_names == {"roy, anne", "anne, roy"}


def test_the_name_in_an_event_of_the_user():
    p = Person.of(["Jo Qwertz"], ["jo@z.example"], [], username="jo", new="anon-1")
    sent = {"name": "Jo Before", "email": "old@z.example", "lang": "fr"}
    gone = {"name": "anon-1", "email": "anon-1", "lang": "fr"}
    assert p.scrub({"sent": sent}, own=True) == ({"sent": gone}, True)
    assert p.scrub(gone, own=True) == (gone, False)
    assert p.scrub({"sent": {**sent, "username": "JO"}})[0]["sent"] == {**gone, "username": "anon-1"}
    # neither an event of another record, nor an object inside
    assert p.scrub({"sent": sent}) == ({"sent": sent}, False)
    assert p.scrub({"sent": {"role": {"name": "Buyers"}}}, own=True)[1] is False
    # a contact is not a user: the name of their customer stays
    c = Person.of(["Jo Qwertz"], ["jo@z.example"], [])
    assert c.scrub({"sent": {"name": "Jo Qwertz"}}, own=True)[1] is False


def test_a_json_of_another_record():
    p = Person.of(["Marc"], ["marc@q.example"], ["514 555 7133"])
    sent = {
        "cCode": "MARC",
        "cName": "Marc",
        "cSalesperson": "marc",
        "contacts": [
            {"cName": "Marc", "cEmail": "MARC@q.example"},
            {"cName": "Marc", "cEmail": "other@q.example"},
            {"cName": "Paul", "cPhone": "5145557133"},
        ],
    }
    out, hit = p.scrub(sent)
    assert hit and out["contacts"][0] == {"cName": "Anonymized", "cEmail": "Anonymized"}
    assert {**out, "contacts": out["contacts"][1:]} == {**sent, "contacts": sent["contacts"][1:]}
    # an event of the person's own record: the name is enough, unless another e-mail is with it
    own, _hit = p.scrub({**sent, "contacts": [{"cName": "marc"}, sent["contacts"][1]]}, own=True)
    assert own["contacts"] == [{"cName": "Anonymized"}, sent["contacts"][1]]
    # the file: their own object, never the others nor the text around their e-mail
    assert p.extract({**sent, "cNotes": "ill; marc@q.example"}) == {
        "cNotes": "marc@q.example",
        "contacts": [sent["contacts"][0]],
    }
    assert p.extract({"cName": "Marc", "contacts": [{"cName": "Paul", "cPhone": "5145557133"}]}) is None
    # what another live record holds stays
    held = p.without(Person.of([], ["marc@q.example"], []))
    assert held.scrub(sent) == (sent, False) and held.extract(sent) is None
    # but in their own record, in the object that names them only
    out, _hit = held.scrub({"cEmail": "marc@q.example", "contacts": sent["contacts"][:1]}, own=True)
    assert out == {"cEmail": "marc@q.example", "contacts": [{"cName": "Anonymized", "cEmail": "Anonymized"}]}
