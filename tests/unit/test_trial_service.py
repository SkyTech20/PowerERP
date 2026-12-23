"""The trial, seat and purge-clock rules (powererp/modules/trial/service.py) on an in-memory repository."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest

from powererp.core import clock, platform_settings
from powererp.core.errors import AppError, NotFound
from powererp.modules.trial.service import (
    FREE_DEFAULTS,
    InactivityService,
    Notifier,
    OwnerService,
    SeatService,
    TrialService,
    day_text,
    due_notices,
    keep_order,
)

T0 = datetime(2027, 1, 4, 15, tzinfo=UTC)


class MemoryRepo:
    """The parts of TrialRepository the services use, on dicts."""

    def __init__(self) -> None:
        self.members_: dict[int, dict[str, Any]] = {}
        self.owner = 1
        self.live: dict[str, Any] | None = None
        self.free = {"id": 1, "code": "FREE", "name_en": "Free", "name_fr": "Gratuit", "version_id": 10}
        self.features: dict[int, dict[str, int | None]] = {10: {}}
        self.items = 0
        self.ended: list[int] = []
        self.accounts: list[dict[str, Any]] = []
        self.purge: dict[int, Any] = {}
        self.sent: dict[int, list[datetime]] = {}
        self.admins = [{"id": 1, "email": "owner@example.com", "lang": "fr"}]

    def add(
        self, uid: int, last: datetime | None, every: bool = False, state: str = "active", reason: str = ""
    ) -> None:
        self.members_[uid] = {
            "user_id": uid,
            "username": f"u{uid}",
            "name": f"User {uid}",
            "email": "",
            "last_login": last,
            "all_companies": every,
            "kind": "internal",
            "seat_state": state,
            "suspended_reason": reason,
        }

    # TrialRepository
    def lock_company(self, account_id: int, company_id: int) -> dict:
        return {"id": company_id, "account_id": account_id}

    def members(self, account_id: int, company_id: int) -> list[dict]:
        return [dict(m) for m in self.members_.values()]

    def owner_id(self, account_id: int) -> int:
        return self.owner

    def live_tier(self, company_id: int, lock: bool = False) -> dict | None:
        return self.live

    def free_plan(self) -> dict:
        return self.free

    def version_features(self, version_id: int | None) -> dict:
        return dict(self.features.get(version_id or 0, {}))

    def published_version(self, plan_id: int) -> int:
        return 10

    def seat_items(self, company_id: int, sub_id: int) -> int:
        return self.items

    def set_seats(self, account_id, company_id, user_ids, state, reason, every) -> None:
        for u in user_ids:
            self.members_[u].update(seat_state=state, suspended_reason=reason if state == "suspended" else "")

    def end_sessions(self, user_ids) -> None:
        self.ended += list(user_ids)

    def admin_contacts(self, account_id: int) -> list[dict]:
        return self.admins

    def account_activity(self) -> list[dict]:
        return self.accounts

    def set_purge_after(self, account_id: int, day: Any) -> None:
        self.purge[account_id] = day

    def notices_sent(self, account_id: int, kind: str, since: datetime) -> int:
        return sum(1 for at in self.sent.get(account_id, []) if at >= since)


class FakeMailer:
    def __init__(self, repo: MemoryRepo | None = None) -> None:
        self.out: list[tuple] = []
        self.repo = repo

    def prepare(self, kind, to, template, lang=None, values=None, account_id=None, company_id=None):
        return (kind, to, template, lang, dict(values or {}), account_id)

    def send(self, out) -> None:
        self.out.append(out)
        if self.repo is not None and out[5] is not None:  # the mail_log row the real sender writes
            self.repo.sent.setdefault(out[5], []).append(clock.utcnow())


@pytest.fixture
def repo() -> MemoryRepo:
    return MemoryRepo()


@pytest.fixture
def seats(repo) -> SeatService:
    return SeatService(repo, lambda: True)  # type: ignore[arg-type]


@pytest.fixture
def frozen():
    clock.freeze(T0)
    yield
    clock.reset()


# ---------------------------------------------------------------- pure rules


def test_due_notices_each_once_and_none_after_the_end():
    ends = T0 + timedelta(days=30)
    assert due_notices(T0, ends, [], T0 + timedelta(days=6, hours=23)) == []
    assert due_notices(T0, ends, [], T0 + timedelta(days=7)) == ["d7"]
    assert due_notices(T0, ends, ["d7"], T0 + timedelta(days=7, hours=1)) == []
    assert due_notices(T0, ends, ["d7"], T0 + timedelta(days=29)) == ["d23", "d28"]  # a job that missed days
    assert due_notices(T0, ends, [], ends) == []


def test_keep_order_owner_then_most_recent_then_never_signed_in():
    rows = [
        {"user_id": 4, "last_login": None},
        {"user_id": 3, "last_login": T0 - timedelta(days=1)},
        {"user_id": 2, "last_login": T0 - timedelta(days=9)},
        {"user_id": 1, "last_login": None},
        {"user_id": 5, "last_login": T0},
    ]
    assert [m["user_id"] for m in keep_order(rows, owner_id=1)] == [1, 5, 3, 2, 4]


def test_day_text_in_both_languages():
    assert day_text(date(2027, 2, 3), "fr") == "3 février 2027"
    assert day_text(date(2027, 2, 3), "en") == "February 3, 2027"


# ---------------------------------------------------------------- seats


def test_the_seat_limit_of_free_paid_and_trial(repo, seats):
    assert seats.limit(31) == FREE_DEFAULTS["limit.seats"]  # no live tier: Free
    repo.features[10] = {"limit.seats": 3}
    assert seats.limit(31) == 3  # the published Free version says so
    repo.live = {"id": 7, "kind": "tier", "plan_id": 2, "plan_version_id": None, "features": {"limit.seats": 10}}
    repo.items = 2
    assert seats.limit(31) == 12  # plan + seat items
    repo.live = {"id": 8, "kind": "trial", "plan_id": 2, "features": {"limit.seats": 10}}
    assert seats.limit(31) == 10  # no item during a trial
    repo.live = {"id": 9, "kind": "tier", "plan_id": 3, "features": {"limit.seats": -1}}
    assert seats.limit(31) == -1


def test_suspend_over_limit_keeps_the_owner_and_the_most_recent(repo, seats):
    repo.add(1, None, every=True)  # the owner never signed in: still first
    repo.add(2, T0 - timedelta(days=3))
    repo.add(3, T0 - timedelta(days=1))
    assert seats.suspend_over_limit(9, 31, "trial_expired", limit=2) == [2]
    assert repo.members_[2]["seat_state"] == "suspended" and repo.members_[2]["suspended_reason"] == "trial_expired"
    assert repo.ended == [2]
    assert seats.suspend_over_limit(9, 31, "trial_expired", limit=2) == []  # nothing more
    assert seats.suspend_over_limit(9, 31, "trial_expired", limit=0) == [3]  # the owner always keeps one


def test_choose_checks_the_list_and_applies_it(repo, seats):
    repo.add(1, T0)
    repo.add(2, T0, state="suspended", reason="trial_expired")
    repo.add(3, T0 - timedelta(days=1))
    for body, code in (
        ({}, "required"),
        ({"keepUserIds": "1"}, "invalid_value"),
        ({"keepUserIds": [True]}, "invalid_value"),
    ):
        with pytest.raises(AppError) as e:
            seats.choose(9, 31, body, 1)
        assert e.value.code == code
    with pytest.raises(AppError) as e:
        seats.choose(9, 31, {"keepUserIds": [1, 2]}, 1)  # Free: one seat
    assert (e.value.code, e.value.detail) == ("invalid_value", {"limit": 1, "used": 2})
    with pytest.raises(AppError) as e:
        seats.choose(9, 31, {"keepUserIds": [2]}, 1)
    assert e.value.detail == {"owner": 1}
    with pytest.raises(AppError) as e:
        seats.choose(9, 31, {"keepUserIds": [1, 99]}, 1)
    assert e.value.code == "unknown_ref"
    view = seats.choose(9, 31, {"keepUserIds": [1]}, 1)
    assert {m["userId"]: (m["seatState"], m["suspendedReason"]) for m in view["members"]} == {
        1: ("active", None),
        2: ("suspended", "seat_limit"),
        3: ("suspended", "seat_limit"),
    }
    assert view["choiceNeeded"] is False and repo.ended == [3]


def test_only_the_owner_starts_the_trial_and_chooses_the_seats(repo, seats):
    """Another administrator (or no person: None) gets 403 forbidden/owner before anything is read or written."""
    repo.add(1, T0)
    repo.add(2, T0)
    trials = TrialService(repo, seats, Notifier(repo, None, lambda: ""), lambda: True)  # type: ignore[arg-type]
    for user in (2, None):
        with pytest.raises(AppError) as e:
            seats.choose(9, 31, {"keepUserIds": [1]}, user)
        assert (e.value.code, e.value.field, e.value.status) == ("forbidden", "owner", 403)
        with pytest.raises(AppError) as e:
            trials.start(9, 31, user)
        assert (e.value.code, e.value.field, e.value.status) == ("forbidden", "owner", 403)
    assert {m["user_id"]: m["seat_state"] for m in repo.members(9, 31)} == {1: "active", 2: "active"}


def test_restore_gives_the_seats_back_up_to_the_new_limit(repo, seats):
    repo.add(1, T0)
    repo.add(2, T0 - timedelta(days=1), state="suspended", reason="trial_expired")
    repo.add(3, T0, state="suspended", reason="seat_limit")
    repo.live = {"id": 7, "kind": "tier", "plan_id": 2, "features": {"limit.seats": 2}}
    assert seats.restore(9, 31) == [3]  # the most recent first
    repo.live = {"id": 7, "kind": "tier", "plan_id": 2, "features": {"limit.seats": 5}}
    assert seats.restore(9, 31) == [2]


def test_single_tenant_has_no_seats(repo):
    single = SeatService(repo, lambda: False)  # type: ignore[arg-type]
    with pytest.raises(NotFound):
        single.view(9, 31)
    trials = TrialService(repo, single, Notifier(repo, None, lambda: ""), lambda: False)  # type: ignore[arg-type]
    assert trials.status(9, 31) == {}
    with pytest.raises(NotFound):
        trials.start(9, 31, 1)


# ---------------------------------------------------------------- the purge clock


def test_the_purge_clock_sets_the_day_only_in_the_notice_window(repo, frozen, monkeypatch):
    monkeypatch.setattr(platform_settings, "inactive_purge_days", lambda: 365)
    monkeypatch.setattr(platform_settings, "inactive_purge_notice_days", lambda: [30, 7])
    monkeypatch.setattr("powererp.modules.trial.service.business_tz", lambda: UTC)
    mailer = FakeMailer(repo)
    svc = InactivityService(repo, Notifier(repo, mailer, lambda: "https://erp.example.ca"))  # type: ignore[arg-type]
    account = {"id": 9, "name": "Nord", "created_at": T0, "purge_after": None, "last_login": T0 - timedelta(days=100)}
    assert svc.process(account) is None and repo.purge == {} and mailer.out == []  # far from the purge
    account["last_login"] = T0 - timedelta(days=340)
    assert svc.process(account) == 30
    day = (T0 - timedelta(days=340) + timedelta(days=365)).date()
    assert repo.purge[9] == day
    assert mailer.out[0][2] == "purge_notice" and mailer.out[0][4]["days"] == 25
    assert mailer.out[0][4]["link"] == "https://erp.example.ca/#/account/plan"
    account["purge_after"] = day
    assert svc.process(account) is None  # sent already
    clock.advance(timedelta(days=20))
    assert svc.process(account) == 7 and len(mailer.out) == 2
    account["last_login"] = clock.utcnow()  # a login: the clock starts again
    assert svc.process(account) is None and repo.purge[9] is None


def test_a_notice_without_a_sender_is_logged_not_raised(repo):
    class NoSender(FakeMailer):
        def prepare(self, *a, **k):
            raise AppError("mail_not_configured", status=503)

    notifier = Notifier(repo, NoSender(), lambda: "")  # type: ignore[arg-type]
    assert notifier.send("trial_notice", "trial_help", 9, 31, lambda lang: {}) == 0
    assert Notifier(repo, None, lambda: "").send("trial_notice", "trial_help", 9, 31, lambda lang: {}) == 0  # type: ignore[arg-type]


# ---------------------------------------------------------------- the owner (wave 6, decision 0040 §16)


class OwnerRepo(MemoryRepo):
    """The owner parts of TrialRepository: the users of account 9 and who may own it."""

    def __init__(self) -> None:
        super().__init__()
        self.users = {
            1: {"id": 1, "name": "Ana", "eligible": True},
            2: {"id": 2, "name": "Luc", "eligible": True},
            3: {"id": 3, "name": "Zoé", "eligible": False},  # not an administrator (or switched off, or invited)
        }
        self.locked = 0

    def lock_account(self, account_id: int) -> bool:
        self.locked += 1
        return True

    def owner_candidate(self, account_id: int, user_id: int) -> dict | None:
        u = self.users.get(user_id)
        return dict(u) if u is not None and account_id == 9 else None

    def set_owner(self, account_id: int, user_id: int) -> None:
        self.owner = user_id

    def user_brief(self, user_id: int | None) -> dict | None:
        u = self.users.get(user_id or 0)
        return {"userId": u["id"], "name": u["name"]} if u else None

    # what the status reads besides: a Free company that never had a trial
    def trial(self, company_id: int, lock: bool = False) -> None:
        return None

    def open_checkout(self, company_id: int, now: datetime) -> bool:
        return False

    def trial_plan(self) -> None:
        return None


def test_the_owner_hands_the_account_to_an_active_administrator():
    repo = OwnerRepo()
    owners = OwnerService(repo, lambda: True)  # type: ignore[arg-type]
    assert owners.view(9, 1) == {"owner": {"userId": 1, "name": "Ana"}, "isOwner": True}
    assert owners.view(9, 2)["isOwner"] is False
    for payload, code, detail in (
        ({}, "required", None),
        ({"userId": ""}, "required", None),
        ({"userId": "2"}, "invalid_value", None),
        ({"userId": False}, "invalid_value", None),
        ({"userId": 1}, "invalid_value", "already_owner"),
        ({"userId": 404}, "unknown_ref", None),
        ({"userId": 3}, "invalid_value", "not_admin"),
    ):
        with pytest.raises(AppError) as e:
            owners.transfer(9, payload, 1)
        assert (e.value.code, e.value.field, e.value.detail) == (code, "userId", detail), payload
    assert repo.owner == 1
    with pytest.raises(AppError) as e:  # another administrator, or no person
        owners.transfer(9, {"userId": 2}, 2)
    assert (e.value.code, e.value.field, e.value.status) == ("forbidden", "owner", 403)
    out, before = owners.transfer(9, {"userId": 2}, 1)
    assert out == {"owner": {"userId": 2, "name": "Luc"}, "isOwner": False} and before == 1
    assert repo.owner == 2 and repo.locked >= 1
    assert owners.owner_of(9) == 2


def test_a_single_client_server_has_no_owner():
    owners = OwnerService(OwnerRepo(), lambda: False)  # type: ignore[arg-type]
    assert owners.owner_of(9) is None  # nobody is protected as the owner
    with pytest.raises(NotFound):
        owners.transfer(9, {"userId": 2}, 1)


def test_the_trial_status_says_who_owns_the_account(seats):
    repo = OwnerRepo()
    trials = TrialService(repo, SeatService(repo, lambda: True), Notifier(repo, None, lambda: ""), lambda: True)  # type: ignore[arg-type]
    mine = trials.status(9, 31, user_id=1)
    assert mine["owner"] == {"userId": 1, "name": "Ana"} and mine["isOwner"] is True
    assert trials.status(9, 31, user_id=2)["isOwner"] is False
    assert trials.status(9, 31)["isOwner"] is False  # no person (a key)


def test_a_company_added_starts_on_free_once():
    repo = OwnerRepo()
    added: list[dict] = []
    repo.add_subscription = lambda values: added.append(values) or 70  # type: ignore[method-assign]
    repo.add_event = lambda values: None  # type: ignore[method-assign]
    trials = TrialService(repo, SeatService(repo, lambda: True), Notifier(repo, None, lambda: ""), lambda: True)  # type: ignore[arg-type]
    assert trials.start_free(9, 32) is True
    assert added[0]["plan_code"] == "FREE" and added[0]["company_id"] == 32
    repo.live = {"id": 70, "kind": "tier", "tier_rank": 0}
    assert trials.start_free(9, 32) is False and len(added) == 1  # it has a tier already
    single = TrialService(repo, SeatService(repo, lambda: False), Notifier(repo, None, lambda: ""), lambda: False)  # type: ignore[arg-type]
    repo.live = None
    assert single.start_free(9, 33) is False
    # no Free plan in the catalog (the registry seed not run): the company is added without a tier, no 409
    repo.free_plan = lambda: None  # type: ignore[method-assign]
    assert trials.start_free(9, 34) is False and len(added) == 1
