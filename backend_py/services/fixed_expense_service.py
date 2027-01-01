"""
Fixed expense service for managing recurring expenses
"""

from typing import List, Optional, Dict, Any
from config.settings import local_now
from database.neon_client import get_neon
from services.recurrence import due_dates, upcoming
from datetime import date, timedelta
import uuid
import logging
import calendar

logger = logging.getLogger(__name__)

def check_schedule(interval: str, day_of_month: Optional[int], day_of_week: Optional[int], month: Optional[int]) -> None:
    """A template without the day its interval needs would never be recorded, and nobody would know."""
    if interval not in ("daily", "weekly", "monthly", "yearly"):
        raise ValueError("fixed_interval must be one of: daily, weekly, monthly, yearly")
    if interval in ("monthly", "yearly") and not 1 <= (day_of_month or 0) <= 31:
        raise ValueError("day_of_month must be between 1 and 31 for monthly/yearly intervals")
    if interval == "weekly" and (day_of_week is None or not 0 <= day_of_week <= 6):
        raise ValueError("day_of_week must be between 0 (Sunday) and 6 (Saturday) for weekly interval")
    if interval == "yearly" and not 1 <= (month or 0) <= 12:
        raise ValueError("month must be between 1 and 12 for yearly intervals")


class FixedExpenseService:
    """Service for managing fixed/recurring expenses"""
    
    def __init__(self):
        self.neon = get_neon()
    
    async def get_fixed_expenses(self, user_id: str) -> List[Dict[str, Any]]:
        """Get all fixed expenses for a user"""
        query = """
            SELECT 
                fe.id,
                fe.user_id,
                fe.amount,
                fe.description,
                fe.fixed_interval,
                fe.fixed_day_of_month,
                fe.fixed_day_of_week,
                fe.is_active,
                fe.currency,
                fe.created_at,
                fe.updated_at,
                fe.fixed_month,
                fe.starts_on,
                fe.ends_on,
                fe.applied_through,
                (SELECT max(recurring_date) FROM transactions WHERE recurring_id = fe.id) as last_recorded,
                c.id as category_id,
                c.name as category_name
            FROM fixed_expenses fe
            LEFT JOIN categories c ON fe.category_id = c.id
            WHERE fe.user_id = $1
            ORDER BY 
                CASE fe.fixed_interval
                    WHEN 'daily' THEN 1
                    WHEN 'weekly' THEN 2
                    WHEN 'monthly' THEN 3
                    WHEN 'yearly' THEN 4
                END,
                fe.fixed_day_of_month ASC NULLS LAST,
                fe.created_at DESC
        """
        
        results = await self.neon.fetch(query, user_id)
        fixed_expenses = []
        today = local_now().date()
        
        for row in results:
            days = upcoming(row, today)
            fixed_expenses.append({
                "id": str(row["id"]),
                "user_id": str(row["user_id"]),
                "category_id": str(row["category_id"]) if row["category_id"] else None,
                "category_name": row.get("category_name", "Uncategorized"),
                "amount": float(row["amount"]),
                "description": row.get("description", ""),
                "fixed_interval": row.get("fixed_interval", "monthly"),
                "day_of_month": row.get("fixed_day_of_month"),
                "day_of_week": row.get("fixed_day_of_week"),
                "month": row.get("fixed_month"),
                "starts_on": row.get("starts_on"),
                "is_active": row.get("is_active", True),
                "currency": row.get("currency", "EUR"),
                "created_at": row.get("created_at"),
                "updated_at": row.get("updated_at"),
                "next_due": days[0] if days else None,
                "due_this_month": [day for day in days if (day.year, day.month) <= (today.year, today.month)],
            })
        
        return fixed_expenses
    
    async def get_fixed_expense(self, fixed_expense_id: str, user_id: str) -> Optional[Dict[str, Any]]:
        """Get a specific fixed expense by ID"""
        query = """
            SELECT 
                fe.id,
                fe.user_id,
                fe.amount,
                fe.description,
                fe.fixed_interval,
                fe.fixed_day_of_month,
                fe.fixed_day_of_week,
                fe.fixed_month,
                fe.is_active,
                fe.currency,
                fe.created_at,
                fe.updated_at,
                c.id as category_id,
                c.name as category_name
            FROM fixed_expenses fe
            LEFT JOIN categories c ON fe.category_id = c.id
            WHERE fe.id = $1 
            AND fe.user_id = $2
        """
        
        result = await self.neon.fetchrow(query, fixed_expense_id, user_id)
        if result:
            return {
                "id": str(result["id"]),
                "user_id": str(result["user_id"]),
                "category_id": str(result["category_id"]) if result["category_id"] else None,
                "category_name": result.get("category_name", "Uncategorized"),
                "amount": float(result["amount"]),
                "description": result.get("description", ""),
                "fixed_interval": result.get("fixed_interval", "monthly"),
                "day_of_month": result.get("fixed_day_of_month"),
                "day_of_week": result.get("fixed_day_of_week"),
                "month": result.get("fixed_month"),
                "is_active": result.get("is_active", True),
                "currency": result.get("currency", "EUR"),
                "created_at": result.get("created_at"),
                "updated_at": result.get("updated_at")
            }
        return None
    
    async def create_fixed_expense(self, fixed_expense_data: Dict[str, Any], user_id: str) -> Dict[str, Any]:
        """Create a new fixed expense"""
        # Get currency (default to EUR)
        currency_code = fixed_expense_data.get("currency", "EUR")
        
        fixed_interval = fixed_expense_data.get("fixed_interval") or "monthly"
        day_of_month = fixed_expense_data.get("day_of_month")
        day_of_week = fixed_expense_data.get("day_of_week")
        fixed_month = fixed_expense_data.get("month")
        today = local_now().date()
        starts_on = fixed_expense_data.get("starts_on")
        if starts_on:
            if starts_on < today - timedelta(days=366):
                raise ValueError("starts_on must be within the last year")
            day_of_month = day_of_month or starts_on.day
            day_of_week = (starts_on.weekday() + 1) % 7 if day_of_week is None else day_of_week
            fixed_month = fixed_month or starts_on.month
        check_schedule(fixed_interval, day_of_month, day_of_week, fixed_month)
        
        # Get or create category
        category_id = await self._get_or_create_category(
            fixed_expense_data.get("category") or fixed_expense_data.get("category_name"),
            user_id
        )
        
        # Create fixed expense template
        fixed_expense_id = str(uuid.uuid4())
        
        query = """
            INSERT INTO fixed_expenses (
                id, user_id, category_id, amount, currency, description,
                fixed_interval, fixed_day_of_month, fixed_day_of_week, is_active,
                fixed_month, applied_through, starts_on, created_at, updated_at
            )
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, NOW(), NOW())
            RETURNING *
        """
        
        result = await self.neon.fetchrow(
            query,
            fixed_expense_id,
            user_id,
            category_id,
            float(fixed_expense_data["amount"]),
            currency_code,
            fixed_expense_data.get("description", ""),
            fixed_interval,
            day_of_month if fixed_interval in ['monthly', 'yearly'] else None,
            day_of_week if fixed_interval == 'weekly' else None,
            fixed_expense_data.get("is_active", True),
            fixed_month if fixed_interval == 'yearly' else None,
            # Without a first day, the current month counts whole.
            (starts_on or today.replace(day=1)) - timedelta(days=1),
            starts_on
        )
        
        if result:
            # Get category name
            cat = await self.neon.fetchrow("SELECT name FROM categories WHERE id = $1", category_id)
            category_name = cat["name"] if cat else "Uncategorized"
            
            return {
                "id": str(result["id"]),
                "user_id": str(result["user_id"]),
                "category_id": str(category_id),
                "category_name": category_name,
                "amount": float(result["amount"]),
                "description": result.get("description", ""),
                "fixed_interval": result.get("fixed_interval", "monthly"),
                "day_of_month": result.get("fixed_day_of_month"),
                "day_of_week": result.get("fixed_day_of_week"),
                "month": result.get("fixed_month"),
                "is_active": result.get("is_active", True),
                "currency": currency_code,
                "created_at": result.get("created_at"),
                "updated_at": result.get("updated_at")
            }
        raise Exception("Failed to create fixed expense")
    
    async def update_fixed_expense(self, fixed_expense_id: str, fixed_expense_data: Dict[str, Any], user_id: str) -> Optional[Dict[str, Any]]:
        """Update an existing fixed expense"""
        schedule = ("fixed_interval", "day_of_month", "day_of_week", "month")
        if any(key in fixed_expense_data for key in schedule):
            current = await self.get_fixed_expense(fixed_expense_id, user_id)
            if not current:
                return None
            check_schedule(*({**current, **fixed_expense_data}[key] for key in schedule))
        
        updates = []
        values = []
        param_index = 1
        
        if "amount" in fixed_expense_data:
            updates.append(f"amount = ${param_index}")
            values.append(float(fixed_expense_data["amount"]))
            param_index += 1
        
        if "description" in fixed_expense_data:
            updates.append(f"description = ${param_index}")
            values.append(fixed_expense_data["description"])
            param_index += 1
        
        for key, column in (("fixed_interval", "fixed_interval"), ("day_of_month", "fixed_day_of_month"),
                            ("day_of_week", "fixed_day_of_week"), ("month", "fixed_month")):
            if key in fixed_expense_data:
                updates.append(f"{column} = ${param_index}")
                values.append(fixed_expense_data[key])
                param_index += 1
        
        if "is_active" in fixed_expense_data:
            updates.append(f"is_active = ${param_index}")
            if fixed_expense_data["is_active"]:
                # Days that went by while it was paused are not charged.
                updates.append(
                    "applied_through = CASE WHEN is_active THEN applied_through "
                    f"ELSE GREATEST(applied_through, ${param_index + 1}) END"
                )
                values.append(True)
                values.append(local_now().date() - timedelta(days=1))
                param_index += 2
            else:
                values.append(False)
                param_index += 1
        
        if "category" in fixed_expense_data or "category_name" in fixed_expense_data:
            category_name = fixed_expense_data.get("category") or fixed_expense_data.get("category_name")
            category_id = await self._get_or_create_category(category_name, user_id)
            updates.append(f"category_id = ${param_index}")
            values.append(category_id)
            param_index += 1
        
        if "currency" in fixed_expense_data:
            currency_code = fixed_expense_data["currency"]
            updates.append(f"currency = ${param_index}")
            values.append(currency_code)
            param_index += 1
        
        if not updates:
            return await self.get_fixed_expense(fixed_expense_id, user_id)
        
        updates.append("updated_at = NOW()")
        
        where_param1 = param_index
        where_param2 = param_index + 1
        values.extend([fixed_expense_id, user_id])
        
        query = f"""
            UPDATE fixed_expenses
            SET {', '.join(updates)}
            WHERE id = ${where_param1} AND user_id = ${where_param2}
            RETURNING *
        """
        
        result = await self.neon.fetchrow(query, *values)
        if result:
            return await self.get_fixed_expense(fixed_expense_id, user_id)
        return None
    
    async def delete_fixed_expense(self, fixed_expense_id: str, user_id: str) -> bool:
        """Soft delete a fixed expense (set is_active=false)"""
        query = """
            UPDATE fixed_expenses
            SET is_active = false, updated_at = NOW()
            WHERE id = $1 AND user_id = $2
            RETURNING id
        """
        
        result = await self.neon.fetchrow(query, fixed_expense_id, user_id)
        return result is not None
    
    async def apply_due(self, today: date, user_id: Optional[str] = None) -> int:
        """Record every recurring expense due up to today and not dealt with yet.

        Does not depend on running on a given day: the server sleeps, so it catches up
        from `applied_through` whenever it wakes. Returns the number of rows created.
        """
        rows = await self.neon.fetch(
            "SELECT f.id FROM fixed_expenses f "
            "JOIN invitations i ON i.user_id = f.user_id AND i.revoked_at IS NULL "
            "WHERE f.is_active AND ($1::text IS NULL OR f.user_id = $1)",
            user_id,
        )
        created = 0
        for row in rows:
            try:
                created += await self._apply_template(row["id"], today)
            except Exception:
                logger.exception("Error applying fixed expense %s", row["id"])
        return created

    async def _apply_template(self, template_id: Any, today: date) -> int:
        pool = await self.neon.get_pool()
        async with pool.acquire() as conn, conn.transaction():
            # The lock keeps two instances from recording the same template at once.
            template = await conn.fetchrow(
                "SELECT * FROM fixed_expenses WHERE id = $1 AND is_active FOR UPDATE", template_id
            )
            if template is None:
                return 0
            done = template["applied_through"]
            start = done + timedelta(days=1) if done else today.replace(day=1)
            if start > today:
                return 0
            created = 0
            for day in due_dates(template, start, today):
                created += await self._record(conn, template, day)
            await conn.execute(
                "UPDATE fixed_expenses SET applied_through = $2 WHERE id = $1", template_id, today
            )
            return created

    async def apply_fixed_expenses_for_month(self, user_id: str, year: int, month: int) -> int:
        """Record a given month on request, up to today. Returns the number of rows created."""
        first = date(year, month, 1)
        last = date(year, month, calendar.monthrange(year, month)[1])
        pool = await self.neon.get_pool()
        created = 0
        async with pool.acquire() as conn, conn.transaction():
            templates = await conn.fetch(
                "SELECT * FROM fixed_expenses WHERE user_id = $1 AND is_active FOR UPDATE", user_id
            )
            for template in templates:
                for day in due_dates(template, first, min(last, local_now().date())):
                    created += await self._record(conn, template, day)
        return created

    async def _record(self, conn: Any, template: Any, day: date) -> int:
        """Create the row for one due day. 0 if it exists, was deleted or is adopted."""
        # Monthly and yearly templates count once a month, even if their day was edited.
        once_a_month = template["fixed_interval"] in ("monthly", "yearly")
        if await conn.fetchval(
            """
            SELECT EXISTS (
                SELECT 1 FROM transactions
                WHERE recurring_id = $1 AND (recurring_date = $2
                    OR ($3 AND date_trunc('month', recurring_date) = date_trunc('month', $2::date)))
            )
            """,
            template["id"], day, once_a_month,
        ):
            return 0

        # Rows created before templates were linked: adopt them instead of duplicating.
        if await conn.fetchval(
            """
            UPDATE transactions
            SET recurring_id = $1, recurring_date = $2, source = 'recurring'
            WHERE id = (
                SELECT id FROM transactions
                WHERE user_id = $3 AND category_id IS NOT DISTINCT FROM $4 AND amount = $5
                    AND description IS NOT DISTINCT FROM $6 AND occurred_at::date = $2
                    AND type = 'expense' AND recurring_id IS NULL
                ORDER BY is_fixed DESC NULLS LAST, created_at LIMIT 1
            )
            RETURNING id
            """,
            template["id"], day, template["user_id"], template["category_id"],
            template["amount"], template["description"],
        ):
            return 0

        account_id = await self._get_or_create_default_account(template["user_id"])
        created = await conn.fetchval(
            """
            INSERT INTO transactions (
                user_id, account_id, category_id, type, amount, currency, description,
                occurred_at, is_fixed, source, recurring_id, recurring_date
            )
            VALUES ($1, $2, $3, 'expense', $4, $5, $6, $7::date, true, 'recurring', $8, $7)
            ON CONFLICT (recurring_id, recurring_date) DO NOTHING
            RETURNING id
            """,
            template["user_id"], account_id, template["category_id"], template["amount"],
            template["currency"], template["description"], day, template["id"],
        )
        return 1 if created else 0

    async def _get_or_create_category(self, category_name: str, user_id: str) -> str:
        """Get or create a category by name"""
        # First try to find existing category
        category = await self.neon.fetchrow(
            """
            SELECT id FROM categories
            WHERE name = $1 AND (user_id = $2 OR user_id IS NULL)
            ORDER BY user_id NULLS LAST, created_at, id
            LIMIT 1
            """,
            category_name,
            user_id
        )
        
        if category:
            return str(category["id"])
        
        # Create new category
        category_id = str(uuid.uuid4())
        await self.neon.execute(
            """
            INSERT INTO categories (id, user_id, name, type, created_at)
            VALUES ($1, $2, $3, 'expense', NOW())
            """,
            category_id,
            user_id,
            category_name
        )
        
        return category_id
    
    async def _get_or_create_default_account(self, user_id: str) -> str:
        """Get or create a default account for the user (following expense_service pattern)"""
        # Check if user has an account
        account = await self.neon.fetchrow(
            "SELECT id FROM accounts WHERE user_id = $1 LIMIT 1",
            user_id
        )
        
        if account:
            return str(account["id"])
        
        # Create default account
        account_id = str(uuid.uuid4())
        await self.neon.execute(
            """
            INSERT INTO accounts (id, user_id, name, type, currency, created_at)
            VALUES ($1, $2, 'Default', 'cash', 'EUR', NOW())
            """,
            account_id,
            user_id
        )
        
        return account_id
