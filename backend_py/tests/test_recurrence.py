from datetime import date

import pytest

from services.recurrence import due_dates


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
