"""The ERP's clock (core/clock.py), the test fixture that freezes it, the correlation id outside a request and the
periodic job runner (core/jobs.py). Decision 0042."""

from datetime import UTC, date, datetime, timedelta

import pytest

from powererp.core import clock as erp_clock
from powererp.core import correlation, tenant, values
from powererp.core.jobs import JobRunner
from powererp.core.tenant import Tenant


def test_the_fixture_freezes_and_moves_the_clock(clock, monkeypatch):
    monkeypatch.setenv("ERP_TIMEZONE", "America/Toronto")
    clock.set(datetime(2026, 12, 1, 4, 30, tzinfo=UTC))  # 23:30 the day before in Toronto
    assert erp_clock.utcnow() == datetime(2026, 12, 1, 4, 30, tzinfo=UTC) == clock.now()
    assert erp_clock.today() == date(2026, 11, 30) == clock.today()
    assert values.today() == "2026-11-30" and values.now() == "2026-11-30T23:30:00"  # the business helpers
    clock.advance(hours=1)
    assert values.today() == "2026-12-01" and erp_clock.now().utcoffset() == timedelta(hours=-5)
    clock.advance(days=30)
    assert values.today() == "2026-12-31"
    clock.set("2027-06-01T09:00:00-04:00")
    assert erp_clock.utcnow() == datetime(2027, 6, 1, 13, 0, tzinfo=UTC)


def test_the_tenant_time_zone_gives_its_day(clock, monkeypatch):
    clock.set(datetime(2026, 12, 1, 5, 30, tzinfo=UTC))
    monkeypatch.setenv("ERP_TIMEZONE", "America/Halifax")
    with tenant.use(Tenant(1, 10, 103, None, "America/Vancouver")):  # the evening of Nov 30
        assert erp_clock.today() == date(2026, 11, 30)
    with tenant.use(Tenant(1, 10, 100, None, None)):  # no zone of its own: ERP_TIMEZONE, 01:30 on Dec 1
        assert erp_clock.today() == date(2026, 12, 1) and erp_clock.now().utcoffset() == timedelta(hours=-4)


def test_a_naive_instant_is_utc_and_reset_gives_the_real_clock():
    try:
        assert erp_clock.freeze(datetime(2026, 1, 2, 3, 4)) == datetime(2026, 1, 2, 3, 4, tzinfo=UTC)
        assert erp_clock.frozen()
    finally:
        erp_clock.reset()
    assert not erp_clock.frozen()
    assert abs(erp_clock.utcnow() - datetime.now(UTC)) < timedelta(seconds=5)


def test_the_callers_read_the_erp_clock(clock):
    """The helpers switched to the clock follow it (a sample of them)."""
    from powererp import settings
    from powererp.core import entitlements
    from powererp.modules.agent_keys import service as agent_keys
    from powererp.modules.auth import service as auth

    at = clock.set(datetime(2030, 5, 6, 7, 8, 9, 123456, tzinfo=UTC))
    assert entitlements.now() == at and agent_keys._now() == at
    assert auth._now() == settings.now() == at.replace(microsecond=0)


def test_the_correlation_id_of_a_job():
    assert correlation.current() == ""
    with correlation.use("job-42") as cid:
        assert cid == correlation.current() == "job-42"
        with correlation.use() as inner:  # a new one
            assert len(inner) == 32 and correlation.current() == inner
        assert correlation.current() == "job-42"
    with correlation.use("bad id with spaces") as cid:
        assert cid != "bad id with spaces" and correlation.usable(cid)
    assert correlation.current() == ""


@pytest.mark.parametrize(
    "value, ok",
    [("abc-123", True), ("a" * 128, True), ("a" * 129, False), ("", False), ("x y", False), ("é", False)],
)
def test_a_usable_request_id(value, ok):
    assert correlation.usable(value) is ok


def test_the_job_runner_runs_the_due_jobs_and_survives_a_failure(clock, caplog):
    runs = []
    runner = JobRunner()
    runner.add("a", lambda: runs.append(("a", correlation.current())), every=60)
    runner.add("boom", lambda: 1 / 0, every=10)
    with pytest.raises(ValueError):
        runner.add("a", lambda: None, every=1)
    assert runner.run_due() == ["a", "boom"]  # both due at once; the failure is logged, the runner goes on
    assert "the job boom failed" in caplog.text
    assert runs[0][0] == "a" and len(runs[0][1]) == 32  # under a correlation id of its own
    assert runner.run_due() == []
    clock.advance(seconds=10)
    assert runner.run_due() == ["boom"]
    clock.advance(seconds=50)
    assert runner.run_due() == ["a", "boom"]
    assert len(runs) == 2


def test_the_job_runner_does_not_start_without_the_scheduler(monkeypatch):
    runner = JobRunner()
    runner.add("a", lambda: None, every=1)
    monkeypatch.setenv("BACKUP_SCHEDULER", "0")
    assert runner.start() is None
    monkeypatch.setenv("BACKUP_SCHEDULER", "1")
    stop = runner.start(tick=3600)
    assert stop is not None
    stop.set()
    assert JobRunner().start() is None  # no job: no thread
