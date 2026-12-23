"""Unit tests of the CRM automation (wave W2 task C): the scoring rules, the web form token, texts and snippet, and
the hooks of LeadService (score on save, after_create). No Flask, no database: tests/test_crm_assignment.py covers
the routes, the round robin under concurrency and the public form end to end."""

from datetime import datetime, timedelta

import pytest

from powererp.core.errors import AppError
from powererp.modules.crm.capture import clean, company_of, new_token, snippet
from powererp.modules.crm.scoring import SUGGESTED, clean_rules, score_of
from tests.unit.crm_memory import build

NOW = datetime(2026, 12, 22, 10, 0)


def _error(fn, *args):
    with pytest.raises(AppError) as e:
        fn(*args)
    return e.value.code, e.value.field


# ------------------------------------------------------------------ scoring rules
def test_the_rules_are_checked_and_normalised():
    assert clean_rules(None) == []
    assert clean_rules(SUGGESTED) == [
        {"cKind": "field", "cField": "cEmail", "iPoints": 10},
        {"cKind": "field", "cField": "cPhone", "iPoints": 10},
        {"cKind": "field", "cField": "cPartnerName", "iPoints": 10},
        {"cKind": "value", "dMin": "10000", "iPoints": 25},
        {"cKind": "recency", "iDays": 7, "iPoints": 25},
        {"cKind": "source", "cValue": "web", "iPoints": 20},
    ]
    assert clean_rules([{"cKind": "territory", "cValue": " qc , ON,,", "iPoints": "-5"}]) == [
        {"cKind": "territory", "iPoints": -5, "cValue": "qc,ON"}
    ]
    assert _error(clean_rules, {"cKind": "field"}) == ("invalid_body", "rules")
    assert _error(clean_rules, ["x"]) == ("invalid_body", "rules")
    assert _error(clean_rules, [{"cKind": "x", "iPoints": 1}]) == ("invalid_choice", "cKind")
    assert _error(clean_rules, [{"cKind": "source", "cValue": " , ", "iPoints": 1}]) == ("required", "cValue")
    assert _error(clean_rules, [{"cKind": "field", "cField": "password", "iPoints": 1}]) == ("invalid_choice", "cField")
    assert _error(clean_rules, [{"cKind": "field", "cField": "cEmail", "iPoints": 101}]) == ("out_of_range", "iPoints")
    assert _error(clean_rules, [{"cKind": "field", "cField": "cEmail", "iPoints": "a"}]) == ("invalid_value", "iPoints")
    assert _error(clean_rules, [{"cKind": "recency", "iDays": 0, "iPoints": 1}]) == ("out_of_range", "iDays")
    assert _error(clean_rules, [{"cKind": "value", "dMin": "-1", "iPoints": 1}]) == ("invalid_value", "dMin")
    assert _error(clean_rules, [{"cKind": "value", "dMin": "NaN", "iPoints": 1}]) == ("invalid_value", "dMin")
    assert _error(clean_rules, [{"cKind": "field", "cField": "cEmail", "iPoints": 1}] * 51) == ("out_of_range", "rules")


def test_the_score_is_the_sum_of_the_rules_that_match_kept_between_0_and_100():
    rules = clean_rules(SUGGESTED)
    lead = {
        "cEmail": "a@b.ca",
        "cPhone": "",
        "cPartnerName": "Alpha",
        "dExpectedRevenue": "12000.00",
        "cSource": "WEB",
        "dCreated": (NOW - timedelta(days=30)).isoformat(),
        "dLastActivity": (NOW - timedelta(days=2)).isoformat(),
    }
    assert score_of(lead, rules, NOW) == 10 + 10 + 25 + 25 + 20  # no phone; the source ignores case
    assert score_of({**lead, "dLastActivity": None}, rules, NOW) == 65  # created 30 days ago: not recent
    assert score_of({**lead, "dExpectedRevenue": "9999.99"}, rules, NOW) == 65
    assert score_of({**lead, "dExpectedRevenue": "abc"}, rules, NOW) == 65
    assert score_of({}, rules, NOW) == 0
    assert score_of(lead, rules + [{"cKind": "field", "cField": "cEmail", "iPoints": 100}], NOW) == 100
    assert score_of(lead, [{"cKind": "field", "cField": "cEmail", "iPoints": -40}], NOW) == 0
    assert (
        score_of({"cProvince": "qc"}, clean_rules([{"cKind": "territory", "cValue": "QC,NB", "iPoints": 30}]), NOW)
        == 30
    )


# ------------------------------------------------------------------ web form
def test_a_token_names_its_company_and_nothing_else_does():
    token = new_token(42)
    assert company_of(token) == 42
    assert company_of(" " + token + " ") == 42
    assert new_token(42) != token
    for bad in ("", "wf_42_short", "wf_x_" + "a" * 32, "xx_42_" + "a" * 32, "wf_42_" + "a" * 32 + "<", None):
        assert company_of(bad) is None, bad


def test_the_texts_of_the_form_lose_their_html_and_are_cut():
    assert clean("  <b>Julie</b>\x00 Tremblay ", 100) == "Julie Tremblay"
    assert clean("x" * 300, 200) == "x" * 200
    assert clean(None, 10) == ""


def test_the_snippet_escapes_what_it_shows_and_carries_the_token():
    html = snippet(
        'https://erp.example.ca/api/v1/public/crm/web-leads"', "wf_1_" + "a" * 32, "en", "<script>x</script>"
    )
    assert "wf_1_" + "a" * 32 in html
    assert "<script>x</script>" not in html and "&lt;script&gt;x&lt;/script&gt;" in html
    assert "web-leads&quot;" in html  # the address cannot close its attribute
    assert 'name="website_url"' in html  # the honeypot
    assert "cf-turnstile" not in html  # no site key: no captcha widget
    assert "cf-turnstile" in snippet("https://x", "wf_1_" + "a" * 32, "fr", "", site_key="0x4AAA")


# ------------------------------------------------------------------ the hooks of LeadService
def test_a_lead_is_scored_on_create_and_on_change_and_the_hooks_see_the_new_lead():
    crm = build()
    leads = crm["leads"]
    seen = []
    leads.scorer = lambda row: 50 if row.get("cEmail") else 10
    leads.after_create.append(lambda row: seen.append((row["iNo"], row["score"])))
    lead = leads.create({"cName": "Alpha", "cTeam": "DIRECT"})
    assert (lead["score"], seen) == (10, [(1, 10)])
    assert leads.update(lead["iNo"], {"cEmail": "a@b.ca"})["score"] == 50
    leads.scorer = lambda row: None  # no rule: the score stays
    assert leads.update(lead["iNo"], {"cEmail": ""})["score"] == 50


def test_without_a_scorer_a_new_lead_scores_0():
    crm = build()
    assert crm["leads"].create({"cName": "Beta", "cTeam": "DIRECT"})["score"] == 0


def test_the_snippet_resets_turnstile_after_a_lead_and_web_is_a_reserved_user_name():
    from powererp.core.security import reserved_username
    from powererp.modules.auth.service import AuthError, UserService

    html = snippet("https://erp.example.ca/api/v1/public/crm/web-leads", "wf_1_" + "a" * 32, "fr", "ok", "site-1")
    assert "turnstile.reset()" in html and 'data-sitekey="site-1"' in html
    # the leads of the form are written by "web": no user may take that name (privacy exports match on it)
    assert reserved_username("web") and reserved_username("WEB")
    with pytest.raises(AuthError) as err:
        UserService.from_payload({"username": "Web", "name": "Someone"})
    assert (err.value.code, err.value.field) == ("invalid_value", "username")
