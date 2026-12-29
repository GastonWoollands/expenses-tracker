"""Which days a recurring expense falls on."""

import calendar
from datetime import date, timedelta
from typing import Any, List, Mapping


def due_dates(template: Mapping[str, Any], start: date, end: date) -> List[date]:
    """Days in [start, end] on which the template is due. Weekdays: 0 = Sunday."""
    if template.get("starts_on"):
        start = max(start, template["starts_on"])
    if template.get("ends_on"):
        end = min(end, template["ends_on"])
    days = (start + timedelta(days=n) for n in range((end - start).days + 1))
    return [day for day in days if _is_due(template, day)]


def _is_due(template: Mapping[str, Any], day: date) -> bool:
    interval = template["fixed_interval"]
    if interval == "daily":
        return True
    if interval == "weekly":
        return (day.weekday() + 1) % 7 == template["fixed_day_of_week"]
    if interval == "yearly" and day.month != template["fixed_month"]:
        return False
    # Day 31 falls on the last day of shorter months.
    last_day = calendar.monthrange(day.year, day.month)[1]
    return day.day == min(template["fixed_day_of_month"] or 1, last_day)
