"""
Runs the real SQL against a throwaway local Postgres. Skipped unless TEST_DATABASE_URL is
set to a unix-socket URL, e.g. postgresql://postgres:@/postgres?host=/path/to/socket/dir
Only a socket URL is accepted, so this can never touch a remote database.
"""

import asyncio
import os
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import asyncpg
import pytest

from chatbot.query_spec import QuerySpec, build_query
from models.expense import ExpenseUpdate
from services.budget_service import BudgetService
from services.expense_service import ExpenseService
from services.fixed_expense_service import FixedExpenseService

URL = os.getenv("TEST_DATABASE_URL", "")
_parts = urlparse(URL)
pytestmark = pytest.mark.skipif(
    not URL or bool(_parts.hostname) or not parse_qs(_parts.query).get("host", [""])[0].startswith("/"),
    reason="TEST_DATABASE_URL is not a local socket URL",
)

ROOT = Path(__file__).resolve().parents[2] / "database"
SCHEMA = (ROOT / "schema.sql").read_text()
MIGRATIONS = [p.read_text() for p in sorted((ROOT / "migrations").glob("*.sql"))]


class Database:
    """Same interface as NeonConfig, inside a schema that is dropped afterwards."""

    def __init__(self, pool):
        self.pool = pool

    async def get_pool(self):
        return self.pool

    async def fetch(self, query, *args):
        return await self.pool.fetch(query, *args)

    async def fetchrow(self, query, *args):
        return await self.pool.fetchrow(query, *args)

    async def fetchval(self, query, *args):
        return await self.pool.fetchval(query, *args)

    async def execute(self, query, *args):
        return await self.pool.execute(query, *args)


def run(scenario, before_migration=None):
    async def main():
        name = f"t{os.getpid()}"
        pool = await asyncpg.create_pool(URL, min_size=1, max_size=5, server_settings={"search_path": name})
        try:
            await pool.execute(f"DROP SCHEMA IF EXISTS {name} CASCADE; CREATE SCHEMA {name}")
            await pool.execute(SCHEMA)
            db = Database(pool)
            await db.execute("INSERT INTO users (id, email) VALUES ('u', 'a@example.com'), ('v', 'b@example.com')")
            db.account = await db.fetchval("INSERT INTO accounts (user_id, name, type) VALUES ('u', 'D', 'cash') RETURNING id")
            db.category = await db.fetchval("INSERT INTO categories (user_id, name, type) VALUES ('u', 'Housing', 'expense') RETURNING id")
            if before_migration:
                await before_migration(db)
            for sql in MIGRATIONS:
                await pool.execute(sql)
            return await scenario(db)
        finally:
            await pool.execute(f"DROP SCHEMA IF EXISTS {name} CASCADE")
            await pool.close()

    return asyncio.run(asyncio.wait_for(main(), 30))


def service(cls, db):
    svc = cls.__new__(cls)
    svc.neon = db
    return svc


async def template(db, interval="monthly", day=2, **extra):
    values = {
        "user_id": "u", "category_id": db.category, "amount": 100, "description": "rent",
        "fixed_interval": interval, "fixed_day_of_month": day, **extra,
    }
    marks = ", ".join(f"${i}" for i in range(1, len(values) + 1))
    return await db.fetchval(
        f"INSERT INTO fixed_expenses ({', '.join(values)}) VALUES ({marks}) RETURNING id", *values.values())


async def spend(db, day, amount=100, description="rent", fixed=True):
    return await db.fetchval(
        "INSERT INTO transactions (user_id, account_id, category_id, type, amount, currency, description, "
        "occurred_at, is_fixed) VALUES ('u', $1, $2, 'expense', $3, 'EUR', $4, $5, $6) RETURNING id",
        db.account, db.category, amount, description, datetime.combine(day, datetime.min.time()), fixed)


async def dates(db):
    return [r["d"] for r in await db.fetch("SELECT occurred_at::date d FROM active_transactions ORDER BY 1")]


def test_rows_of_the_previous_scheduler_are_linked_and_not_repeated():
    month = datetime.now().date().replace(day=1)

    async def before(db):
        await template(db)
        await spend(db, month.replace(day=2))

    async def scenario(db):
        fixed = service(FixedExpenseService, db)
        following = (month + timedelta(days=32)).replace(day=2)
        assert await db.fetchval("SELECT count(*) FROM transactions WHERE recurring_id IS NOT NULL") == 1
        assert await fixed.apply_due(following - timedelta(days=2)) == 0
        assert await fixed.apply_due(following) == 1
        assert await fixed.apply_due(following) == 0
        assert await dates(db) == [month.replace(day=2), following]

    run(scenario, before)


def test_row_created_by_the_old_version_after_the_migration_is_adopted():
    async def scenario(db):
        await template(db, applied_through=date(2026, 12, 31))
        await spend(db, date(2027, 1, 2))
        assert await service(FixedExpenseService, db).apply_due(date(2027, 1, 5)) == 0
        assert await dates(db) == [date(2027, 1, 2)]

    run(scenario)


def test_catches_up_after_sleeping_across_months():
    async def scenario(db):
        await template(db, day=31, applied_through=date(2027, 1, 30))
        assert await service(FixedExpenseService, db).apply_due(date(2027, 3, 10)) == 2
        assert await dates(db) == [date(2027, 1, 31), date(2027, 2, 28)]

    run(scenario)


def test_deleted_or_rescheduled_recurring_expense_does_not_come_back():
    async def scenario(db):
        fixed, expenses = service(FixedExpenseService, db), service(ExpenseService, db)
        tid = await template(db, applied_through=date(2026, 12, 31))
        await fixed.apply_due(date(2027, 1, 5))
        row = await db.fetchval("SELECT id FROM active_transactions")
        assert await expenses.delete_expense(str(row), "u")
        await db.execute("UPDATE fixed_expenses SET fixed_day_of_month = 20, applied_through = '2026-12-31'")
        assert await fixed.apply_due(date(2027, 1, 25)) == 0
        assert await dates(db) == []
        assert await fixed.apply_due(date(2027, 2, 20)) == 1
        assert tid

    run(scenario)


def test_two_instances_do_not_duplicate():
    async def scenario(db):
        await template(db, "daily", None, applied_through=date(2026, 12, 31))
        fixed = service(FixedExpenseService, db)
        created = await asyncio.gather(*(fixed.apply_due(date(2027, 1, 10)) for _ in range(4)))
        assert sum(created) == 10 and len(await dates(db)) == 10

    run(scenario)


def test_paused_days_are_not_charged():
    async def scenario(db):
        fixed = service(FixedExpenseService, db)
        today = datetime.now().date()
        tid = str(await template(db, "daily", None, is_active=False, applied_through=today - timedelta(days=9)))
        await fixed.update_fixed_expense(tid, {"is_active": True}, "u")
        assert await fixed.apply_due(today) == 1
        # Saving it again while active changes nothing.
        await fixed.update_fixed_expense(tid, {"is_active": True, "amount": 5}, "u")
        assert await fixed.apply_due(today) == 0

    run(scenario)


def test_create_through_the_service():
    async def scenario(db):
        fixed = service(FixedExpenseService, db)
        data = {"category": "Housing", "amount": 10, "description": "domain", "day_of_month": 1}
        await fixed.create_fixed_expense(data, "u")
        with pytest.raises(ValueError):
            await fixed.create_fixed_expense({**data, "fixed_interval": "yearly"}, "u")
        today = datetime.now().date()
        assert await fixed.apply_due(today) == 1
        assert await dates(db) == [today.replace(day=1)]

    run(scenario)


def test_deleted_expense_disappears_from_every_read_and_can_be_restored():
    async def scenario(db):
        expenses, budgets = service(ExpenseService, db), service(BudgetService, db)
        day = date(2026, 12, 5)
        await db.execute("INSERT INTO budgets (user_id, category_id, amount, period) VALUES ('u', $1, 50, 'monthly')", db.category)
        keep = str(await spend(db, day, 1, "keep", False))
        gone = str(await spend(db, day, 1000, "gone", False))

        async def reads():
            window = dict(start_date=datetime(2026, 12, 1), end_date=datetime(2026, 12, 31))
            out = {
                "one": await expenses.get_expense(gone, "u"),
                "list": await expenses.get_user_expenses("u"),
                "summary": await expenses.get_expense_summary("u", 12, 2026),
                "categories": await expenses.get_category_breakdown("u", **window),
                "trends": await expenses.get_expense_trends("u", **window),
                "patterns": await expenses.get_spending_patterns("u", **window),
                "top": await expenses.get_top_categories_with_trends("u", **window),
                "fixed": await expenses.get_fixed_vs_variable_comparison("u", **window),
                "budgets": await budgets.get_budgets_with_expenses("u", 12, 2026),
            }
            for op in ("total", "count", "average", "list", "by_category", "by_month", "budget_status"):
                spec = QuerySpec(operation=op, date_from=date(2026, 12, 1), date_to=date(2026, 12, 31))
                sql, args = build_query(spec, "u", day)
                out[op] = [dict(r) for r in await db.fetch(sql, *args)]
            return {name: str(value) for name, value in out.items()}

        both = await reads()
        assert not await expenses.delete_expense(gone, "v")
        assert await expenses.delete_expense(gone, "u")
        assert not await expenses.delete_expense(gone, "u")
        assert await expenses.update_expense(gone, ExpenseUpdate(amount=2), "u") is None
        after = await reads()
        assert [name for name in both if both[name] == after[name]] == []
        assert "gone" not in str(after) and "keep" in after["list"]

        assert await expenses.restore_expense(gone, "v") is None
        assert (await expenses.restore_expense(gone, "u")).id == gone
        assert await reads() == both
        assert keep != gone

    run(scenario)
