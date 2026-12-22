"""Unit tests of the account rules of the users (docs/decisions/0038) that need no database."""

import pytest

from powererp.modules.auth.service import (
    AuthError,
    DetailError,
    limit_reached,
    new_token,
    parse_companies,
    public,
    token_hash,
)


def test_parse_companies():
    assert parse_companies([{"companyId": 3, "branchIds": [9, 7, 9]}, {"companyId": 4}]) == [(3, [7, 9]), (4, [])]
    for bad, code in (
        ("x", "invalid_body"),
        ([1], "invalid_body"),
        ([{"companyId": "3"}], "invalid_body"),
        ([{"companyId": True}], "invalid_body"),
        ([{"companyId": 3, "branchIds": "1"}], "invalid_body"),
        ([{"companyId": 3, "branchIds": ["1"]}], "invalid_body"),
        ([{"companyId": 3}, {"companyId": 3}], "invalid_value"),
    ):
        with pytest.raises(AuthError) as e:
            parse_companies(bad)
        assert (e.value.code, e.value.field) == (code, "companies"), bad


def test_errors_with_an_object_detail():
    assert limit_reached("max_users", 3, 3).to_dict() == {
        "error": "limit_reached",
        "field": "max_users",
        "detail": {"limit": 3, "used": 3},
    }
    err = DetailError("policy_acceptance_required", status=403, info=[{"policy": "terms", "version": 2}])
    assert err.status == 403 and err.to_dict()["detail"] == [{"policy": "terms", "version": 2}]


def test_tokens_are_random_and_only_their_hash_is_kept():
    raw, digest = new_token()
    assert len(raw) >= 43 and digest == token_hash(raw) and raw not in digest and len(digest) == 64
    assert new_token()[0] != raw


def test_public_shows_where_the_user_works():
    row = {
        "id": 1,
        "username": "sub",
        "name": "Sub",
        "email": "s@x.test",
        "role": "USER",
        "lang": "fr",
        "active": True,
        "created_at": None,
        "last_login": None,
        "all_companies": False,
        "email_verified_at": "2026-12-22T00:00:00+00:00",
        "marketing_consent_at": None,
        "companies": [{"companyId": 3, "branchIds": []}],
        "password_hash": "x",
    }
    out = public(row)
    assert out["allCompanies"] is False and out["companies"] == [{"companyId": 3, "branchIds": []}]
    assert out["emailVerified"] is True and out["marketingConsent"] is False and "password_hash" not in out
