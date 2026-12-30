"""
Typed description of a question about expenses.

The LLM fills in this form; it never writes SQL. `build_query` turns it into a
parameterized query that is always bound to the authenticated user.
"""

from datetime import date, timedelta
from typing import Any, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from config.settings import DEFAULT_CURRENCY

MAX_ROWS = 100

Operation = Literal[
    "total", "count", "average", "list", "by_category", "by_month",
    "budget_status", "monthly_income", "unsupported",
]


class UnsupportedQuestion(ValueError):
    """The question cannot be answered. The message is shown to the user."""


class QuerySpec(BaseModel):
    operation: Operation
    transaction_type: Literal["expense", "income"] = "expense"
    date_from: Optional[date] = Field(None, description="First day included, YYYY-MM-DD")
    date_to: Optional[date] = Field(None, description="Last day included, YYYY-MM-DD")
    categories: List[str] = Field(default_factory=list, description="Exact names from the list")
    text: Optional[str] = Field(None, description="Word to look for in the description")
    over_amount: Optional[float] = Field(None, description="Strictly more than")
    under_amount: Optional[float] = Field(None, description="Strictly less than")
    min_amount: Optional[float] = Field(None, description="At least, this amount included")
    max_amount: Optional[float] = Field(None, description="At most, this amount included")
    order_by: Literal["date", "amount"] = "date"
    direction: Literal["desc", "asc"] = Field("desc", description="asc: oldest or smallest first")
    limit: int = 50


class _Args(list):
    """Collects bound values and returns their `$n` placeholder."""

    def bind(self, value: Any) -> str:
        self.append(value)
        return f"${len(self)}"


def _like(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _budget_month(spec: QuerySpec, today: date) -> Tuple[date, date]:
    """First day of the requested month and of the next one. Budgets are monthly in the app."""
    first = (spec.date_from or spec.date_to or today).replace(day=1)
    following = (first + timedelta(days=32)).replace(day=1)
    if spec.date_to and not first <= spec.date_to < following:
        raise UnsupportedQuestion("Solo puedo mirar los presupuestos de un mes cada vez.")
    return first, following


def build_query(spec: QuerySpec, user_id: str, today: date) -> Tuple[str, List[Any]]:
    """Return (sql, args). `$1` is always the user id."""
    if not user_id:
        raise ValueError("user_id is required")
    if spec.operation == "unsupported":
        raise UnsupportedQuestion(
            "Solo sé responder sobre tus gastos, ingresos y presupuestos. "
            "¿Me lo preguntas de otra forma?"
        )

    args = _Args([user_id])

    if spec.operation == "monthly_income":
        return "SELECT monthly_income, currency FROM user_income WHERE user_id = $1", list(args)

    if spec.operation == "budget_status":
        # The whole month, like the web app: fixed expenses are recorded ahead of their day.
        first, following = _budget_month(spec, today)
        start, end = args.bind(first), args.bind(following)
        default_currency = args.bind(DEFAULT_CURRENCY)
        category = (
            f" AND c.name = ANY({args.bind(spec.categories)}::text[])" if spec.categories else ""
        )
        return (
            f"SELECT {start}::date AS month, c.name AS category, b.amount AS budget, b.period, "
            f"COALESCE(t.currency, {default_currency}::text) AS currency, "
            "COALESCE(SUM(t.amount), 0) AS spent "
            "FROM budgets b JOIN categories c ON c.id = b.category_id "
            "LEFT JOIN active_transactions t ON t.category_id = b.category_id "
            "AND t.user_id = b.user_id AND t.type = 'expense' "
            f"AND t.occurred_at >= {start}::date AND t.occurred_at < {end}::date "
            f"WHERE b.user_id = $1{category} "
            "GROUP BY c.name, b.amount, b.period, t.currency ORDER BY c.name",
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
    for operator, amount in (
        (">", spec.over_amount), ("<", spec.under_amount),
        (">=", spec.min_amount), ("<=", spec.max_amount),
    ):
        if amount is not None:
            where.append(f"t.amount {operator} {args.bind(amount)}::float8")

    source = (
        "FROM active_transactions t LEFT JOIN categories c ON c.id = t.category_id "
        f"WHERE {' AND '.join(where)}"
    )
    # Only lists and rankings may be cut short; cutting other rows would hide a currency or a month.
    ranked = spec.operation in ("list", "by_category")
    limit = args.bind(max(1, min(spec.limit, MAX_ROWS)) if ranked else MAX_ROWS)
    direction = "ASC" if spec.direction == "asc" else "DESC"

    # Amounts in different currencies are never added together.
    if spec.operation == "list":
        column = "t.amount" if spec.order_by == "amount" else "t.occurred_at"
        sql = (
            "SELECT t.occurred_at, t.amount, t.currency, t.description, c.name AS category "
            f"{source} ORDER BY {column} {direction}, t.created_at {direction} LIMIT {limit}"
        )
    elif spec.operation == "by_category":
        sql = (
            "SELECT c.name AS category, t.currency, SUM(t.amount) AS total, COUNT(*) AS count "
            f"{source} GROUP BY c.name, t.currency ORDER BY total {direction} LIMIT {limit}"
        )
    elif spec.operation == "by_month":
        sql = (
            "SELECT DATE_TRUNC('month', t.occurred_at) AS month, t.currency, "
            "SUM(t.amount) AS total, COUNT(*) AS count "
            f"{source} GROUP BY 1, t.currency ORDER BY month DESC LIMIT {limit}"
        )
    elif spec.operation == "count":
        sql = f"SELECT COUNT(*) AS count {source} LIMIT {limit}"
    else:
        value = {"total": "SUM(t.amount) AS total", "average": "AVG(t.amount) AS average"}[spec.operation]
        sql = f"SELECT t.currency, {value} {source} GROUP BY t.currency LIMIT {limit}"
    return sql, list(args)
