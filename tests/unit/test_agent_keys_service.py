"""AgentKeyService (docs/decisions/0034) on a memory repository: key format, hashing, admission, rate limit."""

from datetime import UTC, datetime, timedelta

import pytest

from powererp.core.errors import AppError, NotFound
from powererp.modules.agent_keys.service import (
    AgentKeyService,
    key_hash,
    new_key,
    prefix_of,
    redact_query,
    secret_name,
    status_of,
    well_formed,
)

NOW = datetime(2026, 12, 21, 15, 30, 20, tzinfo=UTC)


class MemoryKeys:
    def __init__(self):
        self.rows, self.calls = {}, []
        self.counts = {}

    def exists(self, name):
        return any(r["name"].lower() == name.lower() for r in self.rows.values())

    def add(self, row):
        row = {"id": len(self.rows) + 1, "revoked_at": None, "revoked_by": None, "last_used_at": None, **row}
        self.rows[row["id"]] = row
        return dict(row)

    def all(self):
        return [dict(r) for r in sorted(self.rows.values(), key=lambda r: -r["id"])]

    def get(self, key_id):
        return dict(self.rows[key_id]) if key_id in self.rows else None

    get_for_update = get

    def revoke(self, key_id, by, at):
        self.rows[key_id].update(revoked_at=at, revoked_by=by)
        return dict(self.rows[key_id])

    def by_prefix(self, prefix):
        return [dict(r) for r in self.rows.values() if r["prefix"] == prefix]

    def touch(self, key_id, ip, now, window, every):
        w, n = self.counts.get(key_id, (None, 0))
        self.counts[key_id] = (window, n + 1 if w == window else 1)
        return self.counts[key_id][1]

    def add_activity(self, row):
        self.calls.append({"id": len(self.calls) + 1, **row})

    def activity(self, key_id, f, page, size):
        rows = [c for c in self.calls if c["key_id"] == key_id]
        return len(rows), rows

    def purge(self, before):
        return 0


@pytest.fixture
def svc():
    events, failures = [], []
    s = AgentKeyService(
        MemoryKeys(),
        audit=lambda event, record, details: events.append((event, record, details)),
        failures=lambda ip, since: len([f for f in failures if f[0] == ip]),
        failed=lambda ip, reason: failures.append((ip, reason)),
        throttle=lambda: (3, 10),
        now=lambda: NOW,
    )
    s.events, s.failure_log = events, failures
    return s


def test_key_format_hash_and_prefix():
    key = new_key()
    assert key.startswith("perp_ak_") and len(key) == 51 and well_formed(key)
    assert key != new_key()
    assert len(key_hash(key)) == 64 and key_hash(key) == key_hash(key)
    assert prefix_of(key) == key[8:16]
    assert not well_formed("perp_ak_short") and not well_formed("x" * 51)


def test_secret_query_values_are_redacted():
    assert (
        redact_query("q=a&token=t&apiKey=k&password=p&PWD=x&page=2")
        == "q=a&token=***&apiKey=***&password=***&PWD=***&page=2"
    )
    assert redact_query("token=") == "token="  # nothing to hide
    assert (
        redact_query("sig=1&otp_code=2&cPin=3&credentials=4&shipping=5")
        == "sig=***&otp_code=***&cPin=***&credentials=***&shipping=5"
    )
    assert redact_query("") == ""
    assert len(redact_query("q=" + "x" * 5000)) == 1000


SECRET_NAMES = [
    "token",
    "access_token",
    "client_secret",
    "apiKey",
    "API_KEY",
    "access_key",
    "key",
    "X-Amz-Signature",
    "X-Amz-Credential",
    "sig",
    "code",
    "otp_code",
    "auth_code",
    "code_verifier",
    "cPin",
    "Authorization",
    "password",
    "hmac",
    "jwt",
]
# the business codes of the ERP feeds and words that only contain a secret word stay readable
KEPT_NAMES = ["f_cCode", "SupplierCode", "TermCode", "postalCode", "f_cAuthor", "monkey", "shipping", "COMPANY", "q"]


@pytest.mark.parametrize("name", SECRET_NAMES)
def test_a_secret_parameter_name_is_redacted(name):
    assert secret_name(name), name
    assert redact_query(f"{name}=v&page=1") == f"{name}=***&page=1"


@pytest.mark.parametrize("name", KEPT_NAMES)
def test_a_business_parameter_name_is_kept(name):
    assert not secret_name(name), name
    assert redact_query(f"{name}=v") == f"{name}=v"


def test_status():
    assert status_of({"revoked_at": None, "expires_at": None}, NOW) == "active"
    assert status_of({"revoked_at": None, "expires_at": NOW}, NOW) == "expired"
    assert status_of({"revoked_at": NOW, "expires_at": NOW + timedelta(days=1)}, NOW) == "revoked"


def test_create_shows_the_key_once_and_keeps_its_hash(svc):
    k = svc.create({"name": "robot", "expiresAt": "2026-12-31"}, "admin")
    stored = svc.repo.rows[k["id"]]
    assert stored["key_hash"] == key_hash(k["key"]) and k["key"] not in stored.values()
    assert k["expiresOn"] == "2026-12-31" and k["status"] == "active"
    # the end of the last day in the business time zone (America/Toronto: UTC-5 in December)
    assert stored["expires_at"] == datetime(2027, 1, 1, 5, 0, tzinfo=UTC)
    assert svc.events == [
        ("agent_key_created", "1", {"name": "robot", "prefix": k["prefix"], "expiresOn": "2026-12-31"})
    ]
    assert "key" not in svc.list({})["items"][0]


@pytest.mark.parametrize(
    "payload, error",
    [
        ({}, ("required", "name")),
        ({"name": "two words"}, ("invalid_value", "name")),
        ({"name": "-dash"}, ("invalid_value", "name")),
        ({"name": "ok", "expiresAt": "2026-12-20"}, ("invalid_date", "expiresAt")),
        ({"name": "ok", "expiresAt": "tomorrow"}, ("invalid_date", "expiresAt")),
    ],
)
def test_create_checks(svc, payload, error):
    with pytest.raises(AppError) as e:
        svc.create(payload, "admin")
    assert (e.value.code, e.value.field) == error


def test_duplicate_name_ignoring_case(svc):
    svc.create({"name": "Robot"}, "admin")
    with pytest.raises(AppError) as e:
        svc.create({"name": "robot"}, "admin")
    assert (e.value.code, e.value.status) == ("duplicate", 409)


def test_admit_a_valid_key_then_revoke_it(svc):
    k = svc.create({"name": "robot"}, "admin")
    ok = svc.admit(k["key"], "10.0.0.1")
    assert ok.agent == {"id": k["id"], "name": "robot", "prefix": k["prefix"]} and not ok.error
    svc.revoke(k["id"], "admin")
    refused = svc.admit(k["key"], "10.0.0.1")
    assert (refused.agent, refused.error, refused.status) == (None, "invalid_key", 401)
    with pytest.raises(AppError) as e:
        svc.revoke(k["id"], "admin")
    assert e.value.code == "already_revoked"
    with pytest.raises(NotFound):
        svc.revoke(99, "admin")


def test_wrong_keys_are_throttled_per_address(svc):
    k = svc.create({"name": "robot"}, "admin")
    wrong = "perp_ak_" + "x" * 43
    for _ in range(3):
        assert svc.admit(wrong, "10.0.0.9").status == 401
    for _ in range(3):  # over the limit: 429, and no more failure written
        blocked = svc.admit(wrong, "10.0.0.9")
        assert (blocked.error, blocked.status) == ("too_many_attempts", 429)
    assert svc.failure_log == [("10.0.0.9", "invalid_key")] * 3
    # a valid key is looked up first: the failures of its address never block it
    assert svc.admit(k["key"], "10.0.0.9").agent is not None
    # no address (no remote_addr): not throttled, as the login
    for _ in range(5):
        assert svc.admit(wrong, "").status == 401


def test_rate_limit_fixed_window(svc, monkeypatch):
    monkeypatch.setenv("ERP_AGENT_RATE_LIMIT", "2")
    k = svc.create({"name": "robot"}, "admin")
    assert [svc.admit(k["key"], "ip").status for _ in range(2)] == [200, 200]
    over = svc.admit(k["key"], "ip")
    assert (over.error, over.status, over.retry_after) == ("rate_limited", 429, 40)  # 15:30:20 -> 15:31:00
    assert over.agent is not None  # the refused call is still the key's (logged as its activity)
    monkeypatch.setenv("ERP_AGENT_RATE_LIMIT", "0")
    assert svc.admit(k["key"], "ip").status == 200  # 0: no limit


def test_old_activity_is_purged_every_so_many_calls(svc, monkeypatch):
    from powererp.modules.agent_keys import service as S

    purged = []
    monkeypatch.setattr(S, "PURGE_EVERY", 3)
    monkeypatch.setattr(svc.repo, "purge", lambda before: purged.append(before) or 0)
    for _ in range(7):
        svc.record({"id": 1}, {"method": "GET", "path": "/api/x", "status": 200})
    assert purged == [NOW - timedelta(days=365)] * 2


def test_activity_filters_are_checked(svc):
    k = svc.create({"name": "robot"}, "admin")
    svc.record({"id": k["id"]}, {"method": "GET", "path": "/api/x", "query": "token=abc", "status": 200, "ip": "ip"})
    page = svc.activity(k["id"], {"status": "2xx", "method": "get"})
    assert page["total"] == 1 and page["items"][0]["query"] == "token=***" and page["key"]["name"] == "robot"
    for args, code in (
        ({"method": "FLY"}, "invalid_choice"),
        ({"status": "2x"}, "invalid_value"),
        ({"to": "x"}, "invalid_date"),
    ):
        with pytest.raises(AppError) as e:
            svc.activity(k["id"], args)
        assert e.value.code == code
    with pytest.raises(NotFound):
        svc.activity(99, {})
