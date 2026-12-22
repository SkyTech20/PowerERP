"""Projects (docs/decisions/0026): the master of the accounting system, its screen permission, a project in use is not
deleted, the product's project must exist, and migration 0042 creates one project per project of the products."""

from conftest import new_po
from sqlalchemy import text

from powererp.core import permissions as P


def _project(client, code, desc=None, **over):
    r = client.post("/api/projects", json={"cCode": code, "cDesc": desc or code, **over})
    assert r.status_code == 201, r.get_json()
    return r.get_json()


def _product(client, code, **over):
    body = {"cCode": code, "cDescFR": code, "cStockUOM": "UN", "cCategory": "PAP", **over}
    return client.post("/api/products", json=body)


def test_projects_crud_and_lookup(client):
    row = _project(client, " PRJ-A ", "Chantier A", cDescEN="Site A")
    assert (row["cCode"], row["cDesc"], row["cDescEN"], row["lActive"]) == ("PRJ-A", "Chantier A", "Site A", True)
    r = client.post("/api/projects", json={"cCode": "prj-a", "cDesc": "x"})
    assert (r.status_code, r.get_json()) == (409, {"error": "duplicate", "field": "cCode"})
    assert client.post("/api/projects", json={"cCode": "PRJ-B"}).get_json()["field"] == "cDesc"
    assert client.get("/api/projects/PRJ-A").get_json()["cDesc"] == "Chantier A"
    assert client.get("/api/projects/prj-a").status_code == 404  # the code of a URL matches exactly
    r = client.put("/api/projects/PRJ-A", json={"cCode": "OTHER", "cDesc": "Chantier A2", "cDescEN": "Site A2"})
    assert r.status_code == 200 and r.get_json()["cCode"] == "PRJ-A" and r.get_json()["cDesc"] == "Chantier A2"
    page = client.get("/api/projects?q=chantier").get_json()
    assert [p["cCode"] for p in page["items"]] == ["PRJ-A"]
    assert client.get("/api/lookups/projects?lang=en").get_json() == [{"code": "PRJ-A", "label": "Site A2"}]
    _project(client, "PRJ-OFF", lActive=False)
    assert [r["code"] for r in client.get("/api/lookups/projects").get_json()] == ["PRJ-A"]  # inactive left out
    assert client.delete("/api/projects/PRJ-OFF").status_code == 200
    assert client.get("/api/projects/PRJ-OFF").status_code == 404


def test_the_product_names_an_existing_project_and_a_project_in_use_is_not_deleted(client):
    _project(client, "PRJ-P")
    r = _product(client, "PRJ-PROD-1", cProject="NOPE")
    assert (r.status_code, r.get_json()) == (422, {"error": "unknown_ref", "field": "cProject"})
    r = _product(client, "PRJ-PROD-1", cProject="prj-p")
    assert r.status_code == 201 and r.get_json()["cProject"] == "PRJ-P"  # as the project writes it
    r = client.delete("/api/projects/PRJ-P")
    assert (r.status_code, r.get_json()["error"]) == (409, "in_use")
    # a document line only (a PO line here) is enough too
    _project(client, "PRJ-L")
    lines = [{"cUnique": "1", "cProductDesc": "Service", "dQuantity": "1", "dUnitCost": "10", "cProject": "PRJ-L"}]
    assert new_po(client, "990801", lines=lines).status_code == 201
    assert client.delete("/api/projects/PRJ-L").status_code == 409
    # a project no longer used is deleted
    po = client.get("/api/purchase-orders/990801").get_json()
    po["lines"][0]["cProject"] = ""
    assert client.put("/api/purchase-orders/990801", json=po).status_code == 200
    assert client.delete("/api/projects/PRJ-L").status_code == 200


def test_a_line_with_an_unknown_or_inactive_project_is_refused_on_the_screens(client):
    _project(client, "PRJ-X", lActive=False)
    lines = [{"cUnique": "1", "cProductDesc": "Service", "dQuantity": "1", "dUnitCost": "10", "cProject": "PRJ-X"}]
    r = new_po(client, "990802", lines=lines)
    assert (r.status_code, r.get_json()) == (422, {"error": "unknown_project", "field": "lines", "detail": "1: PRJ-X"})


def test_the_projects_screen_has_its_own_permission():
    assert P.required("ledger.projects_collection", "GET", {}) == ["gl.projects:view"]
    assert P.required("ledger.projects_item", "DELETE", {}) == ["gl.projects:delete"]
    assert "gl.projects:create" in P.all_permissions()
    assert P.required("ledger.gl_collection", "GET", {}) == ["gl.accounts:view"]  # unchanged


def test_migration_0042_creates_the_projects_of_the_products_and_moves_the_line_values(client):
    """Down to 0041 and up again: one project per distinct project of the products (ignoring case, description =
    code), a cGL kept in the JSONB extra of a PO line moved to its column, the roles of gl.accounts given
    gl.projects."""
    from alembic import command

    from powererp import database

    cfg = database.alembic_config()
    with database.engine.begin() as con:
        cfg.attributes["connection"] = con
        command.downgrade(cfg, "0041")
        assert con.execute(text("SELECT to_regclass('public.projects')")).scalar() is None
        con.execute(text("UPDATE products SET project = 'Chantier-1' WHERE code = 'TUBE-T8'"))
        con.execute(text("UPDATE products SET project = 'CHANTIER-1' WHERE code = 'LED-2X4'"))
        con.execute(text("UPDATE products SET project = ' P-2 ' WHERE code = 'LAP-14I7'"))
        line = con.execute(text("SELECT min(id) FROM purchase_order_lines")).scalar()
        con.execute(
            text('UPDATE purchase_order_lines SET extra = extra || \'{"cGL": "5100", "x": 1}\' WHERE id = :i'),
            {"i": line},
        )
        con.execute(
            text("INSERT INTO roles (code, desc_fr, desc_en, active, is_admin) VALUES ('MIG42', 'm', 'm', true, false)")
        )
        con.execute(
            text(
                "INSERT INTO role_permissions (role_code, permission) VALUES "
                "('MIG42', 'gl.accounts:view'), ('MIG42', 'gl.accounts:edit')"
            )
        )
        command.upgrade(cfg, "head")
        rows = con.execute(text("SELECT code, description, desc_en, active FROM projects ORDER BY code")).all()
        # Chantier-1 and CHANTIER-1 are one project (codes ignore case): the first in byte order (COLLATE "C")
        assert [tuple(r) for r in rows] == [("CHANTIER-1", "CHANTIER-1", "", True), ("P-2", "P-2", "", True)]
        gl, extra = con.execute(
            text("SELECT gl_account, extra FROM purchase_order_lines WHERE id = :i"), {"i": line}
        ).one()
        assert gl == "5100" and extra == {"x": 1}
        perms = con.execute(
            text(
                "SELECT rp.permission FROM role_permissions rp JOIN roles r ON r.id = rp.role_id "
                "WHERE r.code = 'MIG42' ORDER BY 1"
            )
        ).scalars()
        assert list(perms) == ["gl.accounts:edit", "gl.accounts:view", "gl.projects:edit", "gl.projects:view"]
    # the products now name the project as it writes it (one code, no spaces), and a save of them is accepted
    codes = {c: client.get(f"/api/products/{c}").get_json()["cProject"] for c in ("TUBE-T8", "LED-2X4", "LAP-14I7")}
    assert codes == {"TUBE-T8": "CHANTIER-1", "LED-2X4": "CHANTIER-1", "LAP-14I7": "P-2"}
    product = client.get("/api/products/TUBE-T8").get_json()
    assert client.put("/api/products/TUBE-T8", json=product).get_json()["cProject"] == "CHANTIER-1"


def test_migration_0042_downgrade_stops_on_projects_entered_by_hand(client):
    import pytest
    from alembic import command

    from powererp import database

    _project(client, "PRJ-H", "Chantier à la main")
    cfg = database.alembic_config()
    with pytest.raises(RuntimeError, match="1 projects entered by hand"):
        with database.engine.begin() as con:
            cfg.attributes["connection"] = con
            command.downgrade(cfg, "0041")
    assert client.get("/api/projects/PRJ-H").status_code == 200  # nothing changed


def test_older_data_without_projects_gets_the_projects_of_its_products(app, client):
    """Data of before decision 0026 (an older JSON dataset): the projects its products name are created."""
    from powererp import database
    from powererp.container import container_of

    with database.engine.begin() as con:
        con.execute(text("UPDATE products SET project = 'OLD-P' WHERE code = 'TUBE-T8'"))
    with database.unit_of_work():
        container_of(app).get("lifecycle").load({"gl": client.get("/api/gl-accounts?size=500").get_json()["items"]})
    row = client.get("/api/projects/OLD-P").get_json()
    assert (row["cDesc"], row["lActive"]) == ("OLD-P", True)
