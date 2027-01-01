from datetime import date

import pytest

from services.recurrence import due_dates, upcoming


@pytest.mark.parametrize("template, start, end, expected", [
    ({"fixed_interval": "monthly", "fixed_day_of_month": 31}, (2027, 2, 1), (2027, 3, 31), [(2027, 2, 28), (2027, 3, 31)]),
    # 0 is Sunday: 3 January 2027.
    ({"fixed_interval": "weekly", "fixed_day_of_week": 0}, (2027, 1, 1), (2027, 1, 14), [(2027, 1, 3), (2027, 1, 10)]),
    ({"fixed_interval": "weekly", "fixed_day_of_week": 6}, (2027, 1, 1), (2027, 1, 7), [(2027, 1, 2)]),
    ({"fixed_interval": "yearly", "fixed_day_of_month": 9, "fixed_month": 4}, (2026, 1, 1), (2027, 4, 30), [(2026, 4, 9), (2027, 4, 9)]),
    ({"fixed_interval": "daily", "starts_on": date(2027, 1, 3), "ends_on": date(2027, 1, 4)}, (2027, 1, 1), (2027, 1, 9), [(2027, 1, 3), (2027, 1, 4)]),
    ({"fixed_interval": "daily"}, (2027, 1, 2), (2027, 1, 1), []),
])
def test_due_dates(template, start, end, expected):
    assert due_dates(template, date(*start), date(*end)) == [date(*d) for d in expected]


MONTHLY = {"fixed_interval": "monthly", "fixed_day_of_month": 20, "is_active": True, "applied_through": date(2027, 1, 18)}


@pytest.mark.parametrize("change, first", [
    ({}, date(2027, 1, 20)),
    # Not recorded yet because the server slept: it is still to come.
    ({"fixed_day_of_month": 10, "applied_through": date(2027, 1, 9)}, date(2027, 1, 10)),
    # Recorded on the 5th and then moved to the 20th: this month is done.
    ({"last_recorded": date(2027, 1, 5)}, date(2027, 2, 20)),
    ({"fixed_interval": "yearly", "fixed_month": 4}, date(2027, 4, 20)),
    ({"is_active": False}, None),
    ({"ends_on": date(2027, 1, 19)}, None),
])
def test_upcoming(change, first):
    days = upcoming({**MONTHLY, **change}, date(2027, 1, 18))
    assert (days[0] if days else None) == first
