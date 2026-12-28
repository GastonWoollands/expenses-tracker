from datetime import date

import pytest
from pydantic import ValidationError

from chatbot.query_spec import QuerySpec, UnsupportedQuestion, build_query

TODAY = date(2026, 12, 28)
QUERIES = ["total", "count", "average", "list", "by_category", "by_month", "budget_status", "monthly_income"]


@pytest.mark.parametrize("operation", QUERIES)
def test_every_query_is_bound_to_the_user(operation):
    sql, args = build_query(QuerySpec(operation=operation), "user-1", TODAY)
    assert args[0] == "user-1"
    assert "user_id = $1" in sql
    assert " OR " not in sql
    assert "user-1" not in sql


@pytest.mark.parametrize("operation", QUERIES)
def test_placeholders_match_arguments(operation):
    import re

    spec = QuerySpec(operation=operation, date_from=TODAY, date_to=TODAY, categories=["Food"],
                     text="gas", min_amount=1, max_amount=9, over_amount=1, under_amount=9)
    sql, args = build_query(spec, "u", TODAY)
    assert {int(n) for n in re.findall(r"\$(\d+)", sql)} == set(range(1, len(args) + 1))


def test_user_text_never_reaches_the_sql():
    hostile = "x' OR 1=1; DROP TABLE users --"
    sql, args = build_query(QuerySpec(operation="list", text=hostile, categories=[hostile]), "u", TODAY)
    assert "DROP" not in sql
    assert [hostile] in args and f"%{hostile}%" in args


def test_like_wildcards_are_literal():
    _, args = build_query(QuerySpec(operation="list", text="50%_a"), "u", TODAY)
    assert "%50\\%\\_a%" in args


def test_last_day_is_included():
    _, args = build_query(QuerySpec(operation="total", date_to=date(2026, 12, 31)), "u", TODAY)
    assert date(2027, 1, 1) in args


def test_totals_never_mix_currencies():
    for operation in ("total", "average", "by_category", "by_month", "budget_status"):
        sql, _ = build_query(QuerySpec(operation=operation), "u", TODAY)
        assert "t.currency" in sql.split("GROUP BY")[1]


def test_limit_is_capped():
    _, args = build_query(QuerySpec(operation="list", limit=10_000), "u", TODAY)
    assert args[-1] == 100


def test_rejects_missing_user_and_unknown_operation():
    with pytest.raises(ValueError):
        build_query(QuerySpec(operation="total"), "", TODAY)
    with pytest.raises(ValidationError):
        QuerySpec(operation="delete")


def test_more_than_excludes_the_amount_itself():
    sql, _ = build_query(QuerySpec(operation="count", over_amount=50, under_amount=80), "u", TODAY)
    assert "t.amount > $" in sql and "t.amount < $" in sql and "=" not in sql.split("t.amount >")[1].split("LIMIT")[0]


def test_cheapest_and_first_sort_ascending():
    for order_by, column in (("amount", "t.amount"), ("date", "t.occurred_at")):
        sql, _ = build_query(QuerySpec(operation="list", order_by=order_by, direction="asc", limit=1), "u", TODAY)
        assert f"ORDER BY {column} ASC" in sql


@pytest.mark.parametrize("operation", ["total", "average", "count", "by_month"])
def test_model_limit_cannot_hide_a_currency_or_a_month(operation):
    _, args = build_query(QuerySpec(operation=operation, limit=1), "u", TODAY)
    assert args[-1] == 100


@pytest.mark.parametrize("dates, expected", [
    ({}, (date(2026, 12, 1), date(2027, 1, 1))),
    ({"date_from": date(2026, 11, 1), "date_to": date(2026, 11, 30)}, (date(2026, 11, 1), date(2026, 12, 1))),
])
def test_budget_covers_the_whole_requested_month(dates, expected):
    _, args = build_query(QuerySpec(operation="budget_status", **dates), "u", TODAY)
    assert (args[1], args[2]) == expected


def test_budget_over_several_months_is_refused():
    spec = QuerySpec(operation="budget_status", date_from=date(2026, 10, 1), date_to=date(2026, 12, 31))
    with pytest.raises(UnsupportedQuestion):
        build_query(spec, "u", TODAY)
