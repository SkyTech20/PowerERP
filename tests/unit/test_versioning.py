"""Unit tests of the stale check of the documents (powererp/core/versioning.py, decision 0041 §11.2)."""

from __future__ import annotations

import pytest

from powererp.core import versioning
from powererp.core.errors import AppError


def code(fn, *args, **kw):
    with pytest.raises(AppError) as e:
        fn(*args, **kw)
    return e.value.code, e.value.field, e.value.status, e.value.detail


def test_if_match_header():
    assert versioning.parse_if_match(None) is None
    assert versioning.parse_if_match("") is None
    assert versioning.parse_if_match("*") is None
    assert versioning.parse_if_match('"3"') == 3
    assert versioning.parse_if_match('W/"12"') == 12
    assert versioning.parse_if_match(" 4 ") == 4
    assert code(versioning.parse_if_match, '"abc"')[:3] == ("invalid_value", "If-Match", 422)


def test_the_version_sent_in_the_body_or_the_header():
    assert versioning.expected({}, None) is None
    assert versioning.expected({"iVersion": ""}, None) is None
    assert versioning.expected({"iVersion": 2}, None) == 2
    assert versioning.expected({"iVersion": "2"}, '"2"') == 2
    assert versioning.expected(None, '"5"') == 5
    assert code(versioning.expected, {"iVersion": "x"})[:2] == ("invalid_value", "iVersion")
    assert code(versioning.expected, {"iVersion": -1})[:2] == ("invalid_value", "iVersion")
    assert code(versioning.expected, {"iVersion": 2}, '"3"')[:3] == ("invalid_value", "iVersion", 422)


def test_check_and_bump():
    row = {"iVersion": 3}
    versioning.check(row, None)  # not sent: not checked
    versioning.check(row, 3)
    assert code(versioning.check, row, 2) == ("stale_version", "iVersion", 409, "3")
    assert code(versioning.check, row, None, required=True)[:3] == ("required", "iVersion", 422)
    assert versioning.bump(row) == 4 and row["iVersion"] == 4
    old = {"iVersion": None}  # a row written before the column: version 0
    versioning.check(old, 0)
    assert versioning.bump(old) == 1
    assert versioning.etag(4) == '"4"'
