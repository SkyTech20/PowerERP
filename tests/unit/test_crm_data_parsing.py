"""The import file reader, the column mapping and the normalizers of the duplicate check (decision 0041 §2.4)."""

from __future__ import annotations

import io

import pytest
from openpyxl import Workbook

from powererp.core.errors import AppError
from powererp.modules.crm_data import parsing
from powererp.modules.crm_data.imports import decode_content
from powererp.modules.sales.normalize import normalize_business_no, normalize_phone


def _error(fn, *args):
    with pytest.raises(AppError) as e:
        fn(*args)
    return e.value.code, e.value.field, e.value.detail


def test_csv_semicolon_utf8_bom_with_blank_rows_and_repeated_headers():
    content = "\ufeffNom;Courriel;;Nom\n\nAlpha;a@x.ca;;dup\n;;;\nBêta;;;\n".encode()
    headers, rows = parsing.read_table("clients.csv", content)
    assert headers == ["Nom", "Courriel", "Column 3", "Nom (2)"]
    assert rows == [(3, ["Alpha", "a@x.ca", "", "dup"]), (5, ["Bêta", "", "", ""])]


def test_csv_comma_and_windows_1252():
    headers, rows = parsing.read_table("x.csv", "Name,City\nÉcole,Montréal\n".encode("cp1252"))
    assert headers == ["Name", "City"] and rows == [(2, ["École", "Montréal"])]


def test_csv_control_characters_are_removed_and_the_breaks_of_a_quoted_cell_kept():
    content = b'\x00Na\x00me;Notes\x1f\nAl\x00pha;"a\tb\r\nc\x0b\nd"\n\x00;\x00\n'
    headers, rows = parsing.read_table("x.csv", content)
    assert headers == ["Name", "Notes"]
    assert rows == [(2, ["Alpha", "a\tb\r\nc\nd"])]
    assert parsing._cell("a\x00b\nc") == "ab\nc"  # an Excel cell too


@pytest.mark.parametrize("encoding", ["utf-16", "utf-16-be", "utf-32"])
def test_a_utf_16_file_is_read_by_its_mark_or_refused(encoding):
    content = "Nom;Ville\r\nÉlan Œuvre;Québec\r\n"
    raw = content.encode(encoding)
    if encoding == "utf-16-be":
        raw = b"\xfe\xff" + raw
    assert parsing.read_table("x.csv", raw) == (["Nom", "Ville"], [(2, ["Élan Œuvre", "Québec"])])
    for bad in (b"\xff\xfe\x00", content.encode("utf-16-le")):  # cut in a character; no mark
        with pytest.raises(AppError) as e:
            parsing.read_table("x.csv", bad)
        assert (e.value.code, e.value.detail) == ("invalid_file", "unreadable")


def test_excel_numbers_dates_and_empty_rows():
    from datetime import date

    book = Workbook()
    sheet = book.active
    sheet.append(["ID", "Name", "Close"])
    sheet.append([1234, "Alpha", date(2027, 1, 15)])
    sheet.append([None, None, None])
    sheet.append([12.5, "Beta", None])
    buf = io.BytesIO()
    book.save(buf)
    headers, rows = parsing.read_table("x.xlsx", buf.getvalue())
    assert headers == ["ID", "Name", "Close"]
    assert rows == [(2, ["1234", "Alpha", "2027-01-15"]), (4, ["12.5", "Beta", ""])]


@pytest.mark.parametrize(
    "name, content, detail",
    [
        ("x.pdf", b"x", "type"),
        ("x.csv", b"", "empty"),
        ("x.csv", b"\n \n", "empty"),
        ("x.xlsx", b"not a zip", "unreadable"),
        ("x.csv", b"a" * (parsing.MAX_BYTES + 1), "too_large"),
    ],
)
def test_files_refused(name, content, detail):
    assert _error(parsing.read_table, name, content) == ("invalid_file", "file", detail)


def test_too_many_rows():
    content = ("Name\n" + "x\n" * (parsing.MAX_ROWS + 1)).encode()
    assert _error(parsing.read_table, "x.csv", content) == ("invalid_file", "file", "too_many_rows")


def test_auto_mapping_english_and_french_one_column_per_field():
    m = parsing.auto_mapping(
        "customers", ["ID externe", "Raison sociale", "Nom", "E-mail", "Téléphone", "NEQ", "Divers"]
    )
    assert m["ID externe"] == "cExternalId" and m["Raison sociale"] == "cLegalName"
    assert m["Nom"] == "cName" and m["E-mail"] == "cEmail" and m["Téléphone"] == "cPhone"
    assert m["NEQ"] == "cBusinessNo" and m["Divers"] == ""
    assert list(m.values()).count("cName") == 1
    # a lead's "Title" is its name, not a job title
    assert parsing.auto_mapping("leads", ["Title", "Company"]) == {"Title": "cName", "Company": "cPartnerName"}


def test_check_mapping():
    headers = ["A", "B", "C"]
    assert parsing.check_mapping("customers", {"A": "cName", "B": ""}, headers) == {"A": "cName", "B": "", "C": ""}
    assert _error(parsing.check_mapping, "customers", {"A": "cEmail"}, headers) == ("required", "mapping", "cName")
    assert _error(parsing.check_mapping, "customers", {"A": "cName", "B": "cName"}, headers)[:2] == (
        "duplicate",
        "mapping",
    )
    assert _error(parsing.check_mapping, "customers", {"Z": "cName"}, headers)[:2] == ("invalid_value", "mapping")
    assert _error(parsing.check_mapping, "customers", {"A": "cNope"}, headers)[:2] == ("invalid_choice", "mapping")
    assert _error(parsing.check_mapping, "contacts", {"A": "cName"}, headers) == ("required", "mapping", "cCustomer")
    assert _error(parsing.check_mapping, "customers", ["A"], headers)[:2] == ("invalid_value", "mapping")


def test_mapped_values_are_trimmed_and_skipped_columns_dropped():
    out = parsing.mapped({"A": "cName", "B": ""}, ["A", "B"], {"A": "  Alpha  ", "B": "x"})
    assert out == {"cName": "Alpha"}


def test_decode_content_base64_and_data_url():
    assert decode_content("TmFtZQo=") == b"Name\n"
    assert decode_content("data:text/csv;base64,TmFtZQo=") == b"Name\n"
    assert _error(decode_content, "***")[:2] == ("invalid_file", "file")


@pytest.mark.parametrize(
    "raw, norm",
    [("(514) 555-0101", "5145550101"), ("+1 514 555 0101", "5145550101"), ("ext", ""), ("", "")],
)
def test_normalize_phone(raw, norm):
    assert normalize_phone(raw) == norm


def test_normalize_business_no():
    assert normalize_business_no(" 1170-000 000 ") == "1170000000"
    assert normalize_business_no("12345 6789 rt0001") == "123456789RT0001"
