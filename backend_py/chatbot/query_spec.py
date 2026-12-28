"""
Typed description of a question about expenses.

The LLM fills in this form; it never writes SQL. `build_query` turns it into a
parameterized query that is always bound to the authenticated user.
"""

from datetime import date, timedelta
from typing import Any, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

MAX_ROWS = 100

Operation = Literal[
    "total", "count", "average", "list", "by_category", "by_month",
    "budget_status", "monthly_income", "unsupported",
]


class QuerySpec(BaseModel):
    operation: Operation
    transaction_type: Literal["expense", "income"] = "expense"
    date_from: Optional[date] = Field(None, description="First day included, YYYY-MM-DD")
    date_to: Optional[date] = Field(None, description="Last day included, YYYY-MM-DD")
    categories: List[str] = Field(default_factory=list, description="Exact names from the list")
    text: Optional[str] = Field(None, description="Word to look for in the description")
    min_amount: Optional[float] = None
    max_amount: Optional[float] = None
    order_by: Literal["date", "amount"] = "date"
    limit: int = 50


class _Args(list):
    """Collects bound values and returns their `$n` placeholder."""

    def bind(self, value: Any) -> str:
        self.append(value)
        return f"${len(self)}"


def _like(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def build_query(spec: QuerySpec, user_id: str, today: date) -> Tuple[str, List[Any]]:
    """Return (sql, args). `$1` is always the user id."""
    if not user_id:
        raise ValueError("user_id is required")
    if spec.operation == "unsupported":
        raise ValueError("unsupported question")

    args = _Args([user_id])

    if spec.operation == "monthly_income":
        return "SELECT monthly_income, currency FROM user_income WHERE user_id = $1", list(args)

    if spec.operation == "budget_status":
        start = args.bind(today.replace(day=1))
        end = args.bind(today + timedelta(days=1))
        category = (
            f" AND c.name = ANY({args.bind(spec.categories)}::text[])" if spec.categories else ""
        )
        return (
            "SELECT c.name AS category, b.amount AS budget, b.period, "
            "COALESCE(SUM(t.amount), 0) AS spent_this_month "
            "FROM budgets b JOIN categories c ON c.id = b.category_id "
            "LEFT JOIN transactions t ON t.category_id = b.category_id "
            "AND t.user_id = b.user_id AND t.type = 'expense' "
            f"AND t.occurred_at >= {start} AND t.occurred_at < {end} "
            f"WHERE b.user_id = $1{category} "
            "GROUP BY c.name, b.amount, b.period ORDER BY c.name",
            list(args),
        )

    where = ["t.user_id = $1", f"t.type = {args.bind(spec.transaction_type)}"]
    if spec.date_from:
        where.append(f"t.occurred_at >= {args.bind(spec.date_from)}")
    if spec.date_to:
        # Exclusive upper bound, so the whole last day is included.
        where.append(f"t.occurred_at < {args.bind(spec.date_to + timedelta(days=1))}")
    if spec.categories:
        where.append(f"c.name = ANY({args.bind(spec.categories)}::text[])")
    if spec.text and spec.text.strip():
        where.append(f"t.description ILIKE {args.bind(_like(spec.text.strip()))}")
    if spec.min_amount is not None:
        where.append(f"t.amount >= {args.bind(spec.min_amount)}::float8")
    if spec.max_amount is not None:
        where.append(f"t.amount <= {args.bind(spec.max_amount)}::float8")

    source = (
        "FROM transactions t LEFT JOIN categories c ON c.id = t.category_id "
        f"WHERE {' AND '.join(where)}"
    )
    limit = args.bind(max(1, min(spec.limit, MAX_ROWS)))

    # Amounts in different currencies are never added together.
    if spec.operation == "list":
        order = "t.amount DESC" if spec.order_by == "amount" else "t.occurred_at DESC"
        sql = (
            "SELECT t.occurred_at, t.amount, t.currency, t.description, c.name AS category "
            f"{source} ORDER BY {order}, t.created_at DESC LIMIT {limit}"
        )
    elif spec.operation == "by_category":
        sql = (
            "SELECT c.name AS category, t.currency, SUM(t.amount) AS total, COUNT(*) AS count "
            f"{source} GROUP BY c.name, t.currency ORDER BY total DESC LIMIT {limit}"
        )
    elif spec.operation == "by_month":
        sql = (
            "SELECT DATE_TRUNC('month', t.occurred_at) AS month, t.currency, "
            "SUM(t.amount) AS total, COUNT(*) AS count "
            f"{source} GROUP BY 1, t.currency ORDER BY month DESC LIMIT {limit}"
        )
    else:
        value = {"total": "SUM(t.amount) AS total", "average": "AVG(t.amount) AS average",
                 "count": "COUNT(*) AS count"}[spec.operation]
        sql = f"SELECT t.currency, {value} {source} GROUP BY t.currency LIMIT {limit}"
    return sql, list(args)
