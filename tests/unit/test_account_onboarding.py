"""The onboarding steps and the plan recommendation (docs/decisions/0040 §10), with a memory repository; the
Turnstile check of core/captcha.py."""

import pytest

from powererp.core.captcha import Turnstile
from powererp.core.errors import AppError
from powererp.modules.account.onboarding import DONE, STEPS, OnboardingService
from powererp.modules.account.recommend import NEEDS, SEATS_INCLUDED, recommend


class MemoryRepo:
    def __init__(self, step="company"):
        self.row = {
            "id": 7,
            "account_id": 3,
            "name": "Co",
            "country": "CA",
            "province": "QC",
            "timezone": "America/Toronto",
            "currency": "CAD",
            "lang": "fr",
            "industry": "",
            "staff_range": "",
            "needs": [],
            "first_objective": "",
            "onboarding_step": step,
            "first_session": "",
        }
        self.demo_accounts = []

    def company(self, company_id, lock=False):
        return dict(self.row) if company_id == 7 else None

    def save_company(self, company_id, values):
        self.row.update(values)

    def set_demo(self, account_id):
        self.demo_accounts.append(account_id)


def service(step="company"):
    repo = MemoryRepo(step)
    loaded = []
    forgotten = []
    svc = OnboardingService(repo, lambda: 7, lambda: loaded.append(1), lambda: forgotten.append(1))
    return svc, repo, loaded, forgotten


COMPANY = {"name": "New name", "province": "BC", "timezone": "America/Vancouver", "currency": "CAD", "lang": "en"}
NEEDS_BODY = {"needs": ["quotes"], "industry": "services", "staffRange": "1"}


def code(fn):
    with pytest.raises(AppError) as e:
        fn()
    return e.value.code, e.value.field


def test_the_steps_move_forward_only_and_never_skip():
    svc, repo, _loaded, forgotten = service()
    assert code(lambda: svc.save("needs", NEEDS_BODY)) == ("step_not_reached", "step")
    assert svc.save("company", COMPANY)["step"] == "needs"
    assert repo.row["timezone"] == "America/Vancouver" and forgotten == [1]
    assert svc.save("needs", NEEDS_BODY)["step"] == "plan"
    assert svc.save("company", COMPANY)["step"] == "plan"  # back to a step reached: no move back
    assert svc.save("plan", {"choice": "free"})["step"] == "first_session"
    assert svc.save("first_session", {"choice": "clean"})["step"] == "maestro"
    assert svc.save("maestro", {})["step"] == DONE
    assert svc.state()["done"] is True and OnboardingService.pending_step(repo.row) is None


def test_the_answers_are_checked():
    svc, _repo, _l, _f = service()
    assert code(lambda: svc.save("company", {**COMPANY, "name": ""})) == ("required", "name")
    assert code(lambda: svc.save("company", {**COMPANY, "country": "US"})) == ("invalid_choice", "country")
    assert code(lambda: svc.save("company", {**COMPANY, "currency": "EUR"})) == ("invalid_choice", "currency")
    svc.save("company", COMPANY)
    assert code(lambda: svc.save("needs", {**NEEDS_BODY, "needs": []})) == ("required", "needs")
    assert code(lambda: svc.save("needs", {**NEEDS_BODY, "staffRange": "9"})) == ("invalid_choice", "staffRange")
    assert code(lambda: svc.save("needs", {**NEEDS_BODY, "firstObjective": "hr"})) == (
        "invalid_choice",
        "firstObjective",
    )
    assert code(lambda: svc.save("nope", {})) == ("not_found", None)


def test_the_demo_is_loaded_once():
    svc, repo, loaded, _f = service("first_session")
    assert svc.save("first_session", {"choice": "demo"})["firstSession"] == "demo"
    assert loaded == [1] and repo.demo_accounts == [3]
    assert svc.save("first_session", {"choice": "demo"})["step"] == "maestro"  # the same choice again: nothing
    assert loaded == [1]
    assert code(lambda: svc.save("first_session", {"choice": "clean"})) == ("already_chosen", "choice")


def test_a_finished_wizard_is_closed_for_good():
    """A company at "done" (every company made before the sign-up): no step is saved, the demo is never loaded."""
    svc, repo, loaded, _f = service(DONE)
    for step, body in (("first_session", {"choice": "demo"}), ("company", COMPANY), ("maestro", {})):
        with pytest.raises(AppError) as e:
            svc.save(step, body)
        assert (e.value.code, e.value.status, e.value.detail) == ("invalid_status", 409, DONE)
    assert loaded == [] and repo.demo_accounts == [] and repo.row["name"] == "Co"


def test_after_the_demo_the_company_step_is_closed():
    svc, repo, _loaded, _f = service("first_session")
    svc.save("first_session", {"choice": "demo"})
    with pytest.raises(AppError) as e:
        svc.save("company", COMPANY)
    assert (e.value.code, e.value.detail) == ("invalid_status", "first_session")
    assert repo.row["timezone"] == "America/Toronto"
    assert svc.save("needs", NEEDS_BODY)["step"] == "maestro"  # the other steps reached may still be saved


def test_nothing_is_saved_outside_the_online_service():
    repo = MemoryRepo("first_session")
    loaded = []
    svc = OnboardingService(repo, lambda: 7, lambda: loaded.append(1), online=lambda: False)
    assert code(lambda: svc.save("first_session", {"choice": "demo"})) == ("not_found", None)
    assert loaded == [] and repo.row["first_session"] == ""


def test_the_recommendation():
    assert recommend(["quotes"], "1")["plan"] == "FREE"
    assert recommend(["quotes"], "2-5") == {
        "plan": "TEAM",
        "categories": ["sales"],
        "seats": 5,
        "extraSeats": 0,
        "assisted": False,
        "needs": {"quotes": "FREE"},
        "coming": [],
    }
    r = recommend(["quotes", "inventory"], "11-20")
    assert (r["plan"], r["categories"], r["extraSeats"]) == ("BUSINESS", ["sales", "supply"], 10)
    r = recommend(["manufacturing", "unknown"], "1")
    assert (r["plan"], r["assisted"], list(r["needs"])) == ("INDUSTRY", True, ["manufacturing"])
    r = recommend(["online_store", "quotes"], "1")  # an unreleased module never decides the plan
    assert (r["plan"], r["coming"]) == ("FREE", ["online_store"])
    assert recommend([], "x")["seats"] == 1
    assert set(SEATS_INCLUDED) == {tier for _c, tier, _r in NEEDS.values()}


def test_turnstile_is_skipped_unless_configured_and_fails_closed():
    calls = []

    def post(url, fields, timeout):
        calls.append(fields)
        if fields["response"] == "down":
            raise OSError("network")
        return {"success": fields["response"] == "ok"}

    off = Turnstile(lambda: "", secret_of=lambda: "s", post=post)
    off.check(None)  # not configured: no check
    t = Turnstile(lambda: "site", secret_of=lambda: "s", post=post)
    assert t.configured()
    with pytest.raises(AppError) as e:
        t.check(None)
    assert (e.value.code, e.value.field) == ("captcha_failed", "captcha")
    with pytest.raises(AppError) as e:
        t.check("bad", "1.2.3.4")
    assert e.value.code == "captcha_failed"
    with pytest.raises(AppError) as e:
        t.check("down")
    assert (e.value.code, e.value.status) == ("captcha_unavailable", 503)
    t.check("ok", "1.2.3.4")
    assert calls[-1] == {"secret": "s", "response": "ok", "remoteip": "1.2.3.4"}
    assert [c["response"] for c in calls] == ["bad", "down", "ok"]


def test_the_steps_are_the_models():
    from powererp.models.core import ONBOARDING_STEPS

    assert (*STEPS, DONE) == tuple(ONBOARDING_STEPS)


def test_the_trial_choice_starts_the_trial_and_the_others_buy_nothing():
    repo = MemoryRepo("plan")
    started = []
    svc = OnboardingService(repo, lambda: 7, lambda: None, start_trial=lambda: started.append(1))
    assert svc.save("plan", {"choice": "free"})["step"] == "first_session" and started == []
    svc.save("plan", {"choice": "subscribe"})
    assert started == []
    svc.save("plan", {"choice": "trial"})
    assert started == [1]


def test_the_trial_choice_saved_again_is_not_an_error_but_the_owner_check_is():
    def used():
        raise AppError("trial_used", status=409)

    def not_owner():
        raise AppError("forbidden", "owner", status=403)

    svc = OnboardingService(MemoryRepo("plan"), lambda: 7, lambda: None, start_trial=used)
    assert svc.save("plan", {"choice": "trial"})["step"] == "first_session"  # the trial runs already
    repo = MemoryRepo("plan")
    svc = OnboardingService(repo, lambda: 7, lambda: None, start_trial=not_owner)
    assert code(lambda: svc.save("plan", {"choice": "trial"})) == ("forbidden", "owner")
    assert repo.row["onboarding_step"] == "plan"  # nothing saved
