"""LegalService on a memory repository (no Flask, no database): effective dates and the notice delay, the gate's
pending list, missing / record, the operator's list, the notice mails."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from powererp.core.errors import AppError
from powererp.modules.legal.service import LegalHooks, LegalService, PolicyError

ZONE = ZoneInfo("America/Toronto")
NOW = datetime(2027, 1, 15, 17, 0, tzinfo=UTC)  # 12:00 in Montréal


class MemoryLegal:
    def __init__(self):
        self.versions = []  # rows of policy_versions
        self.acc = []  # rows of policy_acceptances
        self.admins = []

    def rows(self, policy=None):
        found = [dict(r) for r in self.versions if policy is None or r["policy"] == policy]
        return sorted(found, key=lambda r: (r["policy"], r["version"], r["locale"]))

    def version(self, policy, version, lock=False):
        return [r for r in self.rows(policy) if r["version"] == version]

    def next_version(self, policy):
        return max([r["version"] for r in self.rows(policy)], default=0) + 1

    def has_version(self, policy):
        return bool(self.rows(policy))

    def insert(self, policy, version, contents, by, if_absent=False):
        for loc, text in contents.items():
            self.versions.append(
                {
                    "policy": policy,
                    "version": version,
                    "locale": loc,
                    "content": text,
                    "status": "draft",
                    "effective_at": None,
                    "created_at": NOW,
                    "created_by": by,
                    "published_at": None,
                    "published_by": "",
                }
            )

    def set_contents(self, policy, version, contents):
        for r in self.versions:
            if r["policy"] == policy and r["version"] == version and r["locale"] in contents:
                r["content"] = contents[r["locale"]]

    def delete_draft(self, policy, version):
        self.versions = [r for r in self.versions if not (r["policy"] == policy and r["version"] == version)]

    def publish(self, policy, version, contents, effective_at, by, at):
        for r in self.versions:
            if r["policy"] == policy and r["version"] == version:
                r.update(
                    content=contents[r["locale"]],
                    status="published",
                    effective_at=effective_at,
                    published_by=by,
                    published_at=at,
                )

    def current(self, now):
        out = {}
        for r in self.rows():
            if r["status"] == "published" and r["effective_at"] <= now and r["locale"] == "fr":
                if r["policy"] not in out or r["version"] > out[r["policy"]]["version"]:
                    out[r["policy"]] = {"version": r["version"], "effective_at": r["effective_at"]}
        return out

    def outdated(self, user_id, now):
        out = []
        for policy, cur in sorted(self.current(now).items()):
            best = max([a["version"] for a in self.acc if a["user_id"] == user_id and a["policy"] == policy], default=0)
            if cur["version"] > best:
                out.append({"policy": policy, **cur})
        return out

    def accepted(self, user_id, policy, version):
        return any(a["user_id"] == user_id and a["policy"] == policy and a["version"] == version for a in self.acc)

    def add_acceptance(self, row):
        self.acc.append(row)

    def administrators(self, verified_only):
        return [a for a in self.admins if a.get("verified") or not verified_only]


class FakeMailer:
    def __init__(self, fail=None):
        self.sent = []
        self.fail = fail

    def prepare(self, kind, to, template, lang=None, values=None, account_id=None, company_id=None):
        if self.fail:
            raise AppError(self.fail, status=503)
        return (kind, to, lang, dict(values or {}), account_id)

    def send(self, out):
        self.sent.append(out)


@pytest.fixture
def clock():
    return {"now": NOW}


@pytest.fixture
def repo():
    return MemoryLegal()


def service(repo, clock, mailer=None, url="https://erp.example.test", saas=False):
    hooks = LegalHooks(
        notice_days=lambda: 30,
        zone=lambda: ZONE,
        saas=lambda: saas,
        public_url=lambda: url,
        mailer=mailer,
        clock=lambda: clock["now"],
    )
    return LegalService(repo, hooks)


def seeded(repo, clock, **kw):
    svc = service(repo, clock, **kw)
    texts = {
        (p, loc): f"<h1>{p} {loc}</h1><p>[EFFECTIVE DATE]</p>" for p in ("terms", "privacy") for loc in ("fr", "en")
    }
    assert svc.seed(texts) == ["terms", "privacy"]
    assert svc.seed(texts) == []  # never over a policy that has a version
    return svc


def test_the_first_version_takes_effect_at_once_and_the_date_is_written_in_each_language(repo, clock):
    svc = seeded(repo, clock)
    v = svc.publish("terms", 1, {}, "op")
    assert v["effectiveAt"] == "2027-01-15T17:00:00Z" and v["notified"] == 0
    assert v["contentFr"] == "<h1>terms fr</h1><p>15 janvier 2027</p>"
    assert v["contentEn"] == "<h1>terms en</h1><p>January 15, 2027</p>"
    assert svc.current() == {"terms": {"version": 1, "effectiveAt": "2027-01-15T17:00:00Z"}}
    assert svc.published() is False  # privacy is still a draft


def test_a_day_is_the_start_of_that_day_in_the_platform_zone(repo, clock):
    svc = seeded(repo, clock)
    v = svc.publish("privacy", 1, {"effectiveAt": "2027-03-01"}, "op")
    assert v["effectiveAt"] == "2027-03-01T05:00:00Z"  # midnight in Montréal (EST)
    assert "1er mars 2027" in v["contentFr"]
    with pytest.raises(AppError) as e:
        svc.publish("terms", 1, {"effectiveAt": "2027-01-14"}, "op")  # yesterday
    assert (e.value.code, e.value.field) == ("invalid_date", "effectiveAt")
    with pytest.raises(AppError) as e:
        svc.publish("terms", 1, {"effectiveAt": "15/01/2027"}, "op")
    assert e.value.code == "invalid_date"


def test_a_later_version_needs_the_notice_delay(repo, clock):
    svc = seeded(repo, clock)
    svc.publish("terms", 1, {}, "op")
    assert svc.create("terms", {"contentFr": "<p>v2</p>", "contentEn": "<p>v2</p>"}, "op")["version"] == 2
    with pytest.raises(AppError) as e:
        svc.create("terms", {}, "op")
    assert e.value.code == "draft_exists" and e.value.status == 409
    with pytest.raises(AppError) as e:
        svc.publish("terms", 2, {"effectiveAt": "2027-02-13"}, "op")  # 29 days
    assert (e.value.code, e.value.detail) == ("notice_too_short", "30")
    v = svc.publish("terms", 2, {"effectiveAt": "2027-02-14"}, "op")  # 30 days: allowed
    assert v["effectiveAt"] == "2027-02-14T05:00:00Z"
    listed = {p["policy"]: p for p in svc.policies()}["terms"]
    assert listed["current"]["version"] == 1 and listed["scheduled"]["version"] == 2
    assert [h["version"] for h in listed["history"]] == [1, 2]


def test_the_default_of_a_later_version_is_the_day_after_the_notice(repo, clock):
    svc = seeded(repo, clock)
    svc.publish("terms", 1, {}, "op")
    svc.create("terms", {"contentFr": "<p>v2</p>", "contentEn": "<p>v2</p>"}, "op")
    assert svc.publish("terms", 2, {}, "op")["effectiveAt"] == "2027-02-14T05:00:00Z"
    svc.create("terms", {"contentFr": "<p>v3</p>", "contentEn": "<p>v3</p>"}, "op")
    clock["now"] = NOW + timedelta(days=1)
    with pytest.raises(AppError) as e:  # never before the version already scheduled
        svc.publish("terms", 3, {"effectiveAt": "2027-02-14T04:00:00Z"}, "op")
    assert e.value.code in ("notice_too_short", "invalid_date")


def test_placeholders_need_a_confirmation(repo, clock):
    svc = seeded(repo, clock)
    svc.update("terms", 1, {"contentEn": "<p>[LEGAL NAME] [EFFECTIVE DATE] [NEQ]</p>"})
    with pytest.raises(PolicyError) as e:
        svc.publish("terms", 1, {}, "op")
    assert e.value.to_dict() == {"error": "placeholders_left", "detail": ["[LEGAL NAME]", "[NEQ]"]}
    assert svc.publish("terms", 1, {"confirmPlaceholders": True}, "op")["status"] == "published"


def test_pending_accept_missing_and_record(repo, clock):
    svc = seeded(repo, clock)
    assert svc.pending(7) == [] and svc.missing(None) == []
    svc.publish("terms", 1, {}, "op")
    svc.publish("privacy", 1, {}, "op")
    assert [p["policy"] for p in svc.pending(7)] == ["privacy", "terms"]
    with pytest.raises(PolicyError) as e:
        svc.accept(7, 1, {"policy": "terms", "version": 2}, "1.2.3.4", "UA")
    assert e.value.to_dict() == {"error": "not_current", "detail": 1}
    with pytest.raises(AppError) as e:
        svc.accept(7, 1, {"policy": "terms", "version": True}, "", "")
    assert e.value.field == "version"
    svc.accept(7, 1, {"policy": "terms", "version": 1, "locale": "en"}, "1.2.3.4", "UA")
    svc.accept(7, 1, {"policy": "terms", "version": "1"}, "1.2.3.4", "UA")  # once
    assert [(a["policy"], a["locale"], a["source"]) for a in repo.acc] == [("terms", "en", "app")]
    assert svc.pending(7) == [{"policy": "privacy", "version": 1, "effectiveAt": "2027-01-15T17:00:00Z"}]
    assert svc.missing([{"policy": "terms", "version": 1}]) == [{"policy": "privacy", "version": 1}]
    assert (
        svc.record(
            8, 1, [{"policy": "privacy", "version": 1}, {"policy": "terms", "version": 4}], "xx", "signup", "", ""
        )
        == 1
    )
    assert repo.acc[-1]["locale"] == "fr" and repo.acc[-1]["source"] == "signup"
    with pytest.raises(ValueError):
        svc.record(8, 1, [], "fr", "robot", "", "")


def test_a_published_version_is_never_changed(repo, clock):
    svc = seeded(repo, clock)
    svc.publish("terms", 1, {}, "op")
    for call in (
        lambda: svc.update("terms", 1, {"contentFr": "x"}),
        lambda: svc.delete("terms", 1),
        lambda: svc.publish("terms", 1, {}, "op"),
    ):
        with pytest.raises(AppError) as e:
            call()
        assert e.value.code == "published" and e.value.status == 409
    with pytest.raises(AppError) as e:
        svc.get("cookies", 1)
    assert e.value.code == "invalid_choice"


def test_the_notice_goes_to_each_administrator_in_its_language(repo, clock):
    mailer = FakeMailer()
    svc = seeded(repo, clock, mailer=mailer, saas=True)
    repo.admins = [
        {"email": "a@x.ca", "lang": "fr", "account_id": 1, "verified": True},
        {"email": "b@x.ca", "lang": "en", "account_id": 2, "verified": True},
        {"email": "c@x.ca", "lang": "en", "account_id": 3, "verified": False},  # SaaS: verified addresses only
    ]
    svc.publish("privacy", 1, {}, "op")
    assert mailer.sent == []  # the first version: no notice
    svc.create("privacy", {"contentFr": "<p>2</p>", "contentEn": "<p>2</p>"}, "op")
    assert svc.publish("privacy", 2, {}, "op")["notified"] == 2
    (k1, to1, lang1, v1, acc1), (_k2, to2, lang2, v2, acc2) = mailer.sent
    assert (k1, to1, lang1, acc1) == ("policy_notice", "a@x.ca", "fr", 1)
    assert v1["policy_name"] == "Politique de confidentialité" and v1["effective"] == "14 février 2027"
    assert v1["link"] == "https://erp.example.test/legal/privacy?version=2"
    assert (to2, lang2, acc2, v2["effective"]) == ("b@x.ca", "en", 2, "February 14, 2027")


@pytest.mark.parametrize("mailer,url", [(FakeMailer(fail="mail_not_configured"), "https://x.test"), (FakeMailer(), "")])
def test_without_a_sender_or_a_public_address_the_publish_stands(repo, clock, mailer, url):
    svc = seeded(repo, clock, mailer=mailer, url=url)
    repo.admins = [{"email": "a@x.ca", "lang": "fr", "account_id": 1}]
    svc.publish("terms", 1, {}, "op")
    svc.create("terms", {"contentFr": "<p>2</p>", "contentEn": "<p>2</p>"}, "op")
    v = svc.publish("terms", 2, {}, "op")
    assert v["status"] == "published" and v["notified"] == 0 and mailer.sent == []
