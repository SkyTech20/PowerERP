"""One rule for the normalized phone of the customers and of the leads (0041 section 2.4): the extension is dropped, by
the services and, for the rows that existed before, by migration 0067."""

from alembic import command
from sqlalchemy import text

from powererp import database
from powererp.modules.sales.normalize import normalize_phone

API = "/api/v1/crm"
PHONES = (
    "514 555-0101",
    "514 555-0101 ext. 204",
    "514-555-0102ext204",
    "+1 (514) 555-0103 x204",
    "514.555.0104 POSTE: 12 ",
    "514 555 0105 #7",
    "514 555 0106 Extension 123456",
    "514 555 0107 ext 1234567",
    "514-555 x 0101",
    "x 12",
    "",
)


def _lead(c, **body):
    r = c.post(f"{API}/leads", json={"cName": "x", **body})
    assert r.status_code == 201, r.get_json()
    return r.get_json()


def test_a_lead_and_a_customer_with_the_same_phone_have_the_same_key(admin):
    phone = "514 555-0101 poste 204"
    r = admin.post("/api/customers", json={"cName": "Zqx", "cPhone": phone})
    assert r.status_code == 201, r.get_json()
    assert r.get_json()["cPhoneNorm"] == _lead(admin, cPhone=phone)["cPhoneNorm"] == "5145550101"
    assert _lead(admin, cMobile="(514) 555-0101")["cPhoneNorm"] == "5145550101"


def test_migration_0067_normalizes_the_phones_again_as_the_services(admin):
    """Down to 0066 (the rule before: every digit) and up again, on rows of both tables."""
    for i, phone in enumerate(PHONES):
        assert admin.post("/api/customers", json={"cCode": f"ZQ{i}", "cName": "x", "cPhone": phone}).status_code == 201
        _lead(admin, cPhone=phone)
        _lead(admin, cMobile=phone)
    cfg = database.alembic_config()
    rows = {
        "customers": "SELECT phone, phone_norm FROM customers",
        "crm_leads": "SELECT CASE WHEN phone <> '' THEN phone ELSE mobile END, phone_norm FROM crm_leads",
    }
    with database.engine.connect() as con:
        cfg.attributes["connection"] = con
        change = con.begin()  # around Alembic's own transaction, which would else commit
        try:
            command.downgrade(cfg, "0066")
            for table, q in rows.items():
                got = con.execute(text(q)).all()
                assert len(got) >= len(PHONES), table
                assert [n for _p, n in got] == ["".join(filter(str.isdigit, p))[-10:] for p, _n in got], table
            command.upgrade(cfg, "0067")
            for table, q in rows.items():
                got = con.execute(text(q)).all()
                assert [n for _p, n in got] == [normalize_phone(p) for p, _n in got], table
        finally:
            change.rollback()  # the tables of the other tests are as they were
