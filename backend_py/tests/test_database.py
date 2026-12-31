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

from agent.query_spec import QuerySpec, build_query
from models.expense import ExpenseCreate, ExpenseUpdate, FixedExpenseCreate
from services.access_service import AccessService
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


DECEMBER = dict(start_date=datetime(2026, 12, 1), end_date=datetime(2026, 12, 31))


async def every_read(db, user, expense_id):
    """The result of every way of reading expenses, as text."""
    expenses, budgets = service(ExpenseService, db), service(BudgetService, db)
    out = {
        "one": await expenses.get_expense(expense_id, user),
        "list": await expenses.get_user_expenses(user),
        "summary": await expenses.get_expense_summary(user, 12, 2026),
        "categories": await expenses.get_category_breakdown(user, **DECEMBER),
        "trends": await expenses.get_expense_trends(user, **DECEMBER),
        "patterns": await expenses.get_spending_patterns(user, **DECEMBER),
        "top": await expenses.get_top_categories_with_trends(user, **DECEMBER),
        "fixed": await expenses.get_fixed_vs_variable_comparison(user, **DECEMBER),
        "budgets": await budgets.get_budgets_with_expenses(user, 12, 2026),
    }
    for op in ("total", "count", "average", "list", "by_category", "by_month", "budget_status"):
        spec = QuerySpec(operation=op, date_from=date(2026, 12, 1), date_to=date(2026, 12, 31))
        sql, args = build_query(spec, user, date(2026, 12, 5))
        out[op] = [dict(r) for r in await db.fetch(sql, *args)]
    return {name: str(value) for name, value in out.items()}


async def budget(db):
    await db.execute("INSERT INTO budgets (user_id, category_id, amount, period) VALUES ('u', $1, 50, 'monthly')", db.category)


def test_deleted_expense_disappears_from_every_read_and_can_be_restored():
    async def scenario(db):
        expenses = service(ExpenseService, db)
        await budget(db)
        await spend(db, date(2026, 12, 5), 1, "keep", False)
        gone = str(await spend(db, date(2026, 12, 5), 1000, "gone", False))

        both = await every_read(db, "u", gone)
        assert not await expenses.delete_expense(gone, "v")
        assert await expenses.delete_expense(gone, "u")
        assert not await expenses.delete_expense(gone, "u")
        assert await expenses.update_expense(gone, ExpenseUpdate(amount=2), "u") is None
        after = await every_read(db, "u", gone)
        assert [name for name in both if both[name] == after[name]] == []
        assert "gone" not in str(after) and "keep" in after["list"]

        assert await expenses.restore_expense(gone, "v") is None
        assert (await expenses.restore_expense(gone, "u")).id == gone
        assert await every_read(db, "u", gone) == both

    run(scenario)


def test_the_list_of_recurring_expenses_says_what_is_still_to_come():
    async def scenario(db):
        fixed, today = service(FixedExpenseService, db), datetime.now().date()
        await template(db, "daily", None, applied_through=today)
        (row,) = await fixed.get_fixed_expenses("u")
        assert row["next_due"] == today + timedelta(days=1)
        assert all(today < day and day.month == today.month for day in row["due_this_month"])

    run(scenario)


def test_an_expense_that_repeats_is_written_once_for_each_day_since_the_first():
    async def scenario(db):
        fixed, expenses, today = service(FixedExpenseService, db), service(ExpenseService, db), datetime.now().date()

        async def save(interval, first, name):
            data = FixedExpenseCreate(category="Food", amount=9, description=name, fixed_interval=interval, starts_on=first)
            created = await fixed.create_fixed_expense(data.dict(), "u")
            await fixed.apply_due(today, "u")
            days = await db.fetch("SELECT occurred_at::date AS day FROM active_transactions WHERE description = $1 ORDER BY 1", name)
            return created, [row["day"] for row in days]

        assert (await save("monthly", today, "today"))[1] == [today]
        assert (await save("yearly", today, "every year"))[1] == [today]
        assert (await save("monthly", today + timedelta(days=3), "later"))[1] == []
        assert len((await save("monthly", today.replace(day=1) - timedelta(days=1), "last month"))[1]) in (1, 2)

        # An expense already written becomes the first of the series, not a second one.
        day = datetime.combine(today, datetime.min.time())
        await expenses.create_expense(ExpenseCreate(date=day, amount=9, category="Food", description="mine"), "u")
        created, days = await save("monthly", today, "mine")
        assert days == [today]

        # The same when it was filed under another category of the same name, as the shared ones can be.
        shared = await db.fetchval("INSERT INTO categories (name, type) VALUES ('Food', 'expense') RETURNING id")
        old = await expenses.create_expense(ExpenseCreate(date=day, amount=9, category="Food", description="shared"), "u")
        await db.execute("UPDATE transactions SET category_id = $1 WHERE id = $2", shared, old.id)
        await expenses.update_expense(old.id, ExpenseUpdate(category="Food"), "u")
        assert (await save("monthly", today, "shared"))[1] == [today]

        with pytest.raises(ValueError):
            await save("monthly", today - timedelta(days=400), "typo in the year")
        with pytest.raises(ValueError):
            await fixed.update_fixed_expense(created["id"], {"fixed_interval": "weekly", "day_of_week": None}, "u")
        changed = await fixed.update_fixed_expense(created["id"], {"fixed_interval": "yearly", "month": 4, "day_of_month": 9}, "u")
        assert (changed["fixed_interval"], changed["month"], changed["day_of_month"]) == ("yearly", 4, 9)

    run(scenario)


def test_nobody_reads_or_changes_the_expenses_of_someone_else():
    async def scenario(db):
        expenses, fixed = service(ExpenseService, db), service(FixedExpenseService, db)
        nothing = await every_read(db, "v", "00000000-0000-0000-0000-000000000000")
        await budget(db)
        mine = str(await spend(db, date(2026, 12, 5), 1000, "private", False))
        recurring = str(await template(db))
        assert await every_read(db, "v", mine) == nothing
        assert await expenses.update_expense(mine, ExpenseUpdate(amount=2), "v") is None
        assert await fixed.get_fixed_expenses("v") == []
        assert not await fixed.delete_fixed_expense(recurring, "v")
        assert await db.fetchval("SELECT amount FROM active_transactions") == 1000

    run(scenario)


def test_existing_user_keeps_access_whatever_way_they_sign_in():
    async def only_one(db):
        await db.execute("DELETE FROM users WHERE id = 'v'")

    async def scenario(db):
        access = AccessService(db)
        by_password = await access.sign_in("u", "a@example.com", False)
        by_google = await access.sign_in("another-firebase-id", "A@Example.com", True)
        assert by_password["id"] == by_google["id"] == "u" and by_password["is_admin"]
        assert await access.sign_in("another-firebase-id", "a@example.com", False) is None
        assert not await access.revoke("a@example.com")  # the administrator cannot be locked out

    run(scenario, only_one)


def test_migration_does_not_guess_the_administrator_among_several_users():
    async def scenario(db):
        assert await db.fetchval("SELECT count(*) FROM invitations WHERE is_admin") == 0
        assert await db.fetchval("SELECT count(*) FROM invitations") == 2

    run(scenario)


def test_only_invited_people_with_a_verified_email_get_in():
    async def scenario(db):
        access = AccessService(db)
        assert await access.sign_in("n", "new@example.com", True, "Ana") is None
        assert await access.invite(" New@Example.com ")
        assert not await access.invite("new@example.com")
        with pytest.raises(ValueError):
            await access.invite("nope")
        assert await access.sign_in("x", "new@example.com", False) is None
        assert await db.fetchval("SELECT count(*) FROM users") == 2

        # The web sends several requests at once on the first visit.
        users = await asyncio.gather(*(access.sign_in("n", "new@example.com", True, "Ana") for _ in range(4)))
        assert {(u["id"], u["name"], u["is_admin"]) for u in users} == {("n", "Ana", False)}

    run(scenario)


def test_removed_person_loses_everything_but_their_data():
    async def scenario(db):
        access, fixed = AccessService(db), service(FixedExpenseService, db)
        today = datetime.now().date()
        await db.execute("UPDATE users SET phone_number = '+34600000000' WHERE id = 'u'")
        await template(db, "daily", None, applied_through=today - timedelta(days=9))
        await spend(db, date(2026, 12, 5), 7, "kept", False)
        assert await access.revoke("a@example.com") and not await access.revoke("a@example.com")

        assert await access.sign_in("u", "a@example.com", True) is None
        assert await access.user_by_phone("34600000000") is None
        assert await fixed.apply_due(today) == 0
        assert "a@example.com" not in str(await access.people())

        assert await access.invite("a@example.com")
        assert (await access.sign_in("u", "a@example.com", True))["id"] == "u"
        assert await access.user_by_phone("34600000000") == "u"
        assert await db.fetchval("SELECT description FROM active_transactions") == "kept"
        assert await fixed.apply_due(today) == 1  # today only, not the days away

    run(scenario)


def test_whatsapp_number_belongs_to_whoever_sends_the_code_from_it():
    async def scenario(db):
        access = AccessService(db)
        await db.execute("UPDATE users SET phone_number = '34600000000' WHERE id = 'v'")
        first, _ = await access.create_link_code("u")
        code, _ = await access.create_link_code("u")
        assert code == first  # a second screen does not cancel the first one
        await db.execute("UPDATE whatsapp_link_codes SET expires_at = NOW() + INTERVAL '30 seconds'")
        code, _ = await access.create_link_code("u")
        assert code != first and await access.link_phone(first, "34600000000") is None
        assert await access.has_link_code("u") and not await access.has_link_code("v")
        assert (await access.link_phone(code, "34600000000"))["email"] == "a@example.com"
        assert not await access.has_link_code("u")
        assert await access.user_by_phone("34600000000") == "u"
        assert await db.fetchval("SELECT phone_number FROM users WHERE id = 'v'") is None
        assert await access.link_phone(code, "34611111111") is None  # single use

        code, _ = await access.create_link_code("u")
        await db.execute("UPDATE whatsapp_link_codes SET expires_at = NOW()")
        assert await access.link_phone(code, "34611111111") is None
        assert await access.has_link_code("u")  # expired is not used
        code, _ = await access.create_link_code("u")
        await access.revoke("a@example.com")
        assert await access.link_phone(code, "34611111111") is None

    run(scenario)
