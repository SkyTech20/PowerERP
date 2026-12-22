"""The periods and the warning threshold of the usage meters (docs/decisions/0040 §6): pure functions."""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from powererp.modules.usage.repository import LiveTier
from powererp.modules.usage.service import (
    UsageService,
    add_months,
    anniversary_period,
    crosses_warning,
    is_warning,
    month_period,
)

TORONTO = ZoneInfo("America/Toronto")
REGINA = ZoneInfo("America/Regina")  # UTC-6 all year


def at(text):
    return datetime.fromisoformat(text).astimezone(UTC)


def test_the_free_month_is_the_calendar_month_of_the_company_time_zone():
    assert month_period(at("2026-12-10T15:00:00+00:00"), TORONTO) == (
        at("2026-12-01T05:00:00+00:00"),
        at("2027-01-01T05:00:00+00:00"),
    )
    # 2 a.m. UTC on Jan 1 is still December 31 in Toronto
    assert month_period(at("2027-01-01T02:00:00+00:00"), TORONTO)[0] == at("2026-12-01T05:00:00+00:00")
    # and in Regina the month starts an hour later
    assert month_period(at("2027-01-01T05:30:00+00:00"), REGINA)[0] == at("2026-12-01T06:00:00+00:00")
    # a month across the change of time (March: EST -> EDT)
    assert month_period(at("2027-03-15T12:00:00+00:00"), TORONTO) == (
        at("2027-03-01T05:00:00+00:00"),
        at("2027-04-01T04:00:00+00:00"),
    )


def test_months_keep_the_anchor_day_or_the_last_day_of_a_short_month():
    anchor = at("2027-01-31T10:00:00+00:00")
    assert add_months(anchor, 1) == at("2027-02-28T10:00:00+00:00")
    assert add_months(anchor, 2) == at("2027-03-31T10:00:00+00:00")
    assert add_months(anchor, 13) == at("2028-02-29T10:00:00+00:00")
    assert add_months(anchor, -2) == at("2026-11-30T10:00:00+00:00")


def test_the_paid_period_is_the_monthly_anniversary_of_the_anchor():
    anchor = at("2026-12-15T05:00:00+00:00")
    assert anniversary_period(at("2026-12-20T00:00:00+00:00"), anchor) == (
        anchor,
        at("2027-01-15T05:00:00+00:00"),
    )
    assert anniversary_period(at("2027-01-15T05:00:00+00:00"), anchor)[0] == at("2027-01-15T05:00:00+00:00")
    assert anniversary_period(at("2027-01-15T04:59:59+00:00"), anchor)[0] == anchor
    # an annual plan resets its runs monthly too: two years later, still the 15th
    assert anniversary_period(at("2028-12-31T00:00:00+00:00"), anchor) == (
        at("2028-12-15T05:00:00+00:00"),
        at("2029-01-15T05:00:00+00:00"),
    )


def test_the_warning_is_at_80_percent_once():
    assert crosses_warning(10, 7, 8) and not crosses_warning(10, 8, 9) and not crosses_warning(10, 6, 7)
    assert crosses_warning(3, 2, 3)  # 80% of 3 is 2.4: the third unit
    assert crosses_warning(5, 3, 4) and not crosses_warning(0, 0, 1)
    assert is_warning(500, 400) and not is_warning(500, 399) and not is_warning(0, 0)


def tier(kind="tier", **features):
    return LiveTier(1, kind, "free", "FREE", 0, dict(features), None, at("2026-12-01T05:00:00+00:00"), None)


def test_the_allowance_of_a_meter():
    allowance = UsageService.allowance_of
    free = tier(**{"quota.quotes_month": 10, "quota.invoices_month": 5, "quota.ai_runs_month": 3})
    assert (allowance(free, "quotes"), allowance(free, "invoices"), allowance(free, "ai_runs")) == (10, 5, 3)
    paid = tier(**{"quota.quotes_month": -1, "quota.ai_runs_month": 500})
    assert allowance(paid, "quotes") is None and allowance(paid, "invoices") is None  # not metered
    assert allowance(tier(), "ai_runs") == 0  # no run included
    assert allowance(tier(**{"quota.ai_runs_month": -1}), "ai_runs") is None  # unlimited
    trial = tier("trial", **{"quota.ai_runs_month": 500, "trial.ai_runs_total": 30})
    assert allowance(trial, "ai_runs") == 30  # the trial's own bucket replaces the monthly allowance
