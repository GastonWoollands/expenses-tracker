"""
What the agent can do. The model chooses the tools; the limits live here, not in its prompt:

- The user is fixed when the toolbox is created and is never an argument.
- Expenses are named by short references ("g1") that exist only for rows of this user
  shown in this conversation, so the model cannot reach any other row.
- Every argument is validated. What is wrong goes back to the model, which can correct it.
- Deleting can be undone, and a single message can delete only a few expenses.
"""

import asyncio
import logging
from collections import defaultdict
from datetime import date, datetime
from textwrap import shorten
from typing import Any, Dict, Iterable, List, Literal, Optional, Set

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from config.categories import BOT_CATEGORIES
from config.settings import DEFAULT_CURRENCY
from models.expense import Expense, ExpenseCreate, ExpenseUpdate
from utils.spanish import CATEGORIES as SPANISH, format_amount, format_day

from .query_spec import QuerySpec, UnsupportedQuestion, build_query

logger = logging.getLogger(__name__)

MAX_DELETES = 3
MAX_ROWS_SHOWN = 30
MAX_ASKED = 10
NO_CATEGORY = "Uncategorized"
IN_ENGLISH = {spanish.lower(): name.lower() for name, spanish in SPANISH.items()}
Amount = Field(gt=0, le=1_000_000, description="In euros")
Day = Field(None, description="YYYY-MM-DD")


class ToolError(ValueError):
    """The model gets this message and can try again or ask the user."""


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class RecordExpense(Args):
    """Write down a purchase the user has made. Call it once per purchase. Not before the user has said the amount."""
    amount_said: str = Field(description="The amount copied from the user's messages exactly as written there. Empty if they have not said it")
    amount: float = Amount
    category: str = Field(description="The closest name in the list of categories")
    description: str = Field(min_length=1, max_length=200, description="Shop or concept in a few words, without the amount or the date")
    day: Optional[date] = Field(None, description="YYYY-MM-DD. Leave out if the user mentions no day")


class Filters(Args):
    date_from: Optional[date] = Field(None, description="First day, YYYY-MM-DD")
    date_to: Optional[date] = Field(None, description="Last day, included")
    categories: List[str] = Field(default_factory=list, description="Only if a category is meant")
    text: Optional[str] = Field(None, description="Shop or concept to look for, singular stem")
    over_amount: Optional[float] = Field(None, description="Strictly more than")
    under_amount: Optional[float] = Field(None, description="Strictly less than")
    min_amount: Optional[float] = Field(None, description="At least")
    max_amount: Optional[float] = Field(None, description="At most")


class FindExpenses(Filters):
    """Look up individual expenses, to answer about them or to get the ref needed to change one."""
    order_by: Literal["date", "amount"] = "date"
    direction: Literal["desc", "asc"] = Field("desc", description="asc: oldest or smallest first")
    limit: int = Field(10, ge=1, le=MAX_ROWS_SHOWN)


class SpendingReport(Filters):
    """Exact figures: totals, averages, rankings, monthly evolution, budgets and income. Never add amounts up yourself."""
    operation: Literal["total", "count", "average", "by_category", "by_month", "budget_status", "monthly_income"] = Field(
        description="by_category: split or ranking. by_month: evolution, or comparison of months (dates covering all of them). "
                    "budget_status: one month")
    transaction_type: Literal["expense", "income"] = "expense"


class UpdateExpense(Args):
    """Correct an expense that is already written down. Send only what changes."""
    ref: str = Field(description='Reference of the expense, such as "g1"')
    also_fits: List[str] = Field(description="Refs of other expenses the user could mean instead. Empty if the conversation makes it clear: they chose this one, mean the last one, or nothing else fits")
    amount: Optional[float] = Field(None, gt=0, le=1_000_000, description="In euros")
    category: Optional[str] = Field(None, description="The closest name in the list of categories")
    description: Optional[str] = Field(None, min_length=1, max_length=200)
    day: Optional[date] = Day


class DeleteExpense(Args):
    """Remove an expense, only when the user asks for it to be removed."""
    ref: str = Field(description='Reference of the expense, such as "g1"')
    also_fits: List[str] = Field(description="Refs of other expenses the user could mean instead. Empty if the conversation makes it clear: they chose this one, mean the last one, or nothing else fits")


class RestoreExpense(Args):
    """Bring back an expense that was deleted in this conversation."""
    ref: str = Field(description='Reference of the deleted expense, such as "g1"')


READ_TOOLS = {"find_expenses": FindExpenses, "spending_report": SpendingReport}
WRITE_TOOLS = {
    "record_expense": RecordExpense, "update_expense": UpdateExpense,
    "delete_expense": DeleteExpense, "restore_expense": RestoreExpense,
}


def _problem(error: ValidationError) -> str:
    return "; ".join(f"{'.'.join(map(str, e['loc'])) or 'arguments'}: {e['msg']}" for e in error.errors())


def _compact(schema: Any) -> Any:
    """The same schema without what the model does not need: it is paid for in every call."""
    if isinstance(schema, list):
        return [_compact(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    options = [option for option in schema.get("anyOf", []) if option != {"type": "null"}]
    if len(options) == 1:  # optional: leaving it out of "required" already says so
        schema = {**{k: v for k, v in schema.items() if k != "anyOf"}, **options[0]}
    return {
        key: {name: _compact(value) for name, value in content.items()} if key == "properties" else _compact(content)
        for key, content in schema.items()
        if key not in ("title", "additionalProperties", "description" if "properties" in schema else "")
        and not (key == "default" and content in (None, []))
    }


class Toolbox:
    """The tools of one user during one message."""

    def __init__(self, user_id: str, expenses: Any, queries: Any, categories: List[str],
                 today: date, read_on: date, can_write: bool = True, asked: Iterable[str] = (), said: Iterable[str] = ()):
        self._user_id = user_id
        self._expenses = expenses
        self._queries = queries
        # Two stored names can differ only in case: the shared "Technology" and the user's own "technology".
        self._categories: Dict[str, List[str]] = defaultdict(list)
        for name in categories:
            self._categories[name.lower()].append(name)
        self._today = today  # the day the message was written: "ayer" is relative to it
        self._read_on = read_on
        self._tools = {**READ_TOOLS, **WRITE_TOOLS} if can_write else READ_TOOLS
        self._said = [text.casefold() for text in said]  # what the user has written in this conversation
        self._refs: Dict[str, str] = {}
        self._lines: Dict[str, str] = {}  # how each one is shown when the user has to choose
        self._deletes = 0
        self._doubtful: Set[str] = set()
        self._asked = list(asked)[:MAX_ASKED]
        self.changes: List[Dict[str, Any]] = []  # what was really done, for the memory
        self.receipts: List[str] = []  # the same, for the user
        self.rejected = False  # a change was asked for and not made
        self.uncertain = False  # a change failed halfway: it may be in the database or not

    def declarations(self) -> List[Dict[str, Any]]:
        return [
            {"type": "function", "name": name, "description": args.__doc__, "parameters": _compact(args.model_json_schema())}
            for name, args in self._tools.items()
        ]

    async def call(self, name: str, arguments: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        """Run a tool. Mistakes of the model come back as {"error": ...}; failures of ours are raised."""
        try:
            if name not in self._tools:
                raise ToolError(f"There is no tool called {name}")
            try:
                args = self._tools[name].model_validate(arguments or {})
            except ValidationError as e:
                raise ToolError(_problem(e)) from None
            run = getattr(self, f"_{name}")(args)
            result = await (self._to_the_end(run) if name in WRITE_TOOLS else run)
            logger.info("Tool %s: ok", name)
            return result
        except (ToolError, UnsupportedQuestion) as e:
            self.rejected |= name in WRITE_TOOLS
            logger.info("Tool %s: rejected", name)
            return {"error": str(e)}

    async def _to_the_end(self, change: Any) -> Dict[str, Any]:
        """A change that has started is finished even if time runs out, so it is known whether it was made."""
        task = asyncio.ensure_future(change)
        try:
            try:
                return await asyncio.shield(task)
            except asyncio.CancelledError:
                await task
                raise
        except (ToolError, asyncio.CancelledError):
            raise
        except Exception:
            self.uncertain = True
            raise

    # Names the model sees -----------------------------------------------------

    def ref_for(self, expense_id: Any) -> str:
        expense_id = str(expense_id)
        for ref, known in self._refs.items():
            if known == expense_id:
                return ref
        ref = f"g{len(self._refs) + 1}"
        self._refs[ref] = expense_id
        return ref

    def _id(self, ref: str) -> str:
        if ref not in self._refs:
            raise ToolError(f"There is no expense {ref}. Use find_expenses to get its ref")
        return self._refs[ref]

    def _only(self, args: Any) -> str:
        """The expense to touch, unless the model itself sees that it could be another one."""
        expense_id = self._id(args.ref)
        doubtful = {ref for ref in args.also_fits if ref != args.ref}
        if doubtful:
            self._doubtful |= doubtful | {args.ref}
        if expense_id in self._asked:
            if doubtful:
                raise ToolError("Nothing was changed. You asked the user which of these they meant. If their answer says "
                                "something true of this one and not of the others, such as its amount, day or position, "
                                "call again with also_fits empty. Agreeing or repeating the request chooses none: ask again")
            self._doubtful.clear()  # the user has chosen
        elif args.ref in self._doubtful:  # until the user answers, in another message
            raise ToolError("Nothing was changed: several expenses fit. Show them to the user and ask which one")
        return expense_id

    def ask(self, refs: Iterable[str]) -> None:
        """The answer asks the user to choose between these expenses."""
        self._doubtful |= set(refs)

    async def view_asked(self) -> List[Dict[str, Any]]:
        found = [await self._expenses.get_expense(expense_id, self._user_id) for expense_id in self._asked]
        return [self.view(expense) for expense in found if expense]

    @property
    def doubtful(self) -> List[str]:
        """Expenses the user has to choose from. To be passed as `asked` with their next message."""
        return [self._refs[ref] for ref in self._doubtful if ref in self._refs]

    def _category(self, name: str) -> str:
        names = self._stored_categories(name)
        return next((stored for stored in names if stored in BOT_CATEGORIES), names[-1])

    def _stored_categories(self, name: str) -> List[str]:
        name = name.strip().lower()
        found = self._categories.get(name) or self._categories.get(IN_ENGLISH.get(name, ""))
        if not found:
            raise ToolError(f"There is no category {name}. The categories are: {', '.join(BOT_CATEGORIES)}")
        return found

    def _day(self, day: date) -> Dict[str, str]:
        return {"day": day.isoformat(), "day_in_words": format_day(day, self._today)}

    def _line(self, amount: str, category: Optional[str], description: Optional[str], day: date) -> str:
        text = (description or "").strip()
        return f"{amount} en {category or NO_CATEGORY}. {text[:1].upper()}{text[1:]}, {format_day(day, self._read_on)}"

    def _view(self, expense_id: Any, amount: str, category: Optional[str], description: Optional[str], day: date) -> Dict[str, Any]:
        ref = self.ref_for(expense_id)
        self._lines[ref] = self._line(amount, category, description, day)
        return {"ref": ref, "amount": amount, "category": category or NO_CATEGORY, "description": description, **self._day(day)}

    def view(self, expense: Expense) -> Dict[str, Any]:
        return self._view(expense.id, format_amount(expense.amount, expense.currency), expense.category,
                          expense.description, expense.date.date())

    def view_row(self, row: Dict[str, Any]) -> Dict[str, Any]:
        return self._view(row["id"], format_amount(row["amount"], row["currency"]), row["category"],
                          row["description"], row["occurred_at"].date())

    def options(self, refs: Iterable[str]) -> List[str]:
        """The expenses the user has to choose from, one per line."""
        lines = [f"- {self._lines[ref]}" for ref in dict.fromkeys(refs) if ref in self._lines]
        return lines if len(lines) > 1 else []

    def _done(self, action: str, title: str, expense: Expense, before: Optional[Expense] = None) -> Dict[str, Any]:
        amount = format_amount(expense.amount, expense.currency)
        self.receipts.append(
            f"{title}\n- Category: {expense.category}\n- Amount: {expense.amount:.2f}\n"
            f"- Date: {expense.date.date()}\n- Description: {shorten(expense.description, 120, placeholder='…')}"
        )
        change: Dict[str, Any] = {"action": action, "expense": self.view(expense)}
        if before:
            change["before"] = self.view(before)
        self.changes.append({**change, "id": str(expense.id)})
        return {"ok": True, **change}

    # Tools --------------------------------------------------------------------

    async def _record_expense(self, args: RecordExpense) -> Dict[str, Any]:
        day = args.day or self._today
        quote = args.amount_said.casefold()
        if not quote or not any(quote in text for text in self._said):
            raise ToolError("Nothing was written down: amount_said is not in the user's messages. "
                            "Copy it exactly, or if they have not said how much it was, ask")
        expense = await self._expenses.create_expense(
            ExpenseCreate(
                amount=args.amount, category=self._category(args.category), description=args.description,
                date=datetime.combine(day, datetime.min.time()), currency=DEFAULT_CURRENCY,
            ),
            self._user_id,
        )
        return self._done("recorded", "Expense saved!", expense)

    async def _update_expense(self, args: UpdateExpense) -> Dict[str, Any]:
        if not args.model_dump(exclude_none=True, exclude={"ref", "also_fits"}):
            raise ToolError("Nothing to change was given")
        expense_id = self._only(args)
        before = await self._expenses.get_expense(expense_id, self._user_id)
        updated = before and await self._expenses.update_expense(
            expense_id,
            ExpenseUpdate(
                amount=args.amount, category=self._category(args.category) if args.category else None,
                description=args.description, date=datetime.combine(args.day, datetime.min.time()) if args.day else None,
            ),
            self._user_id,
        )
        if not updated:
            raise ToolError(f"The expense {args.ref} no longer exists")
        return self._done("updated", "Expense updated!", updated, before)

    async def _delete_expense(self, args: DeleteExpense) -> Dict[str, Any]:
        if self._deletes >= MAX_DELETES:
            raise ToolError(f"At most {MAX_DELETES} expenses can be deleted per message. For more, the user has the web")
        expense_id = self._only(args)
        expense = await self._expenses.get_expense(expense_id, self._user_id)
        if not expense or not await self._expenses.delete_expense(expense_id, self._user_id):
            raise ToolError(f"The expense {args.ref} no longer exists")
        self._deletes += 1
        return self._done("deleted", "Expense deleted!", expense)

    async def _restore_expense(self, args: RestoreExpense) -> Dict[str, Any]:
        expense_id = self._id(args.ref)
        if await self._expenses.get_expense(expense_id, self._user_id):
            raise ToolError(f"The expense {args.ref} is not deleted, so there is nothing to restore")
        expense = await self._expenses.restore_expense(expense_id, self._user_id)
        if not expense:
            raise ToolError(f"The expense {args.ref} cannot be restored")
        return self._done("restored", "Expense restored!", expense)

    async def _find_expenses(self, args: FindExpenses) -> Dict[str, Any]:
        rows = await self._query(QuerySpec(operation="list", **self._filters(args)))
        return {"expenses": [
            self.view_row(row) for row in rows
        ], "there_may_be_more": len(rows) == args.limit}

    async def _spending_report(self, args: SpendingReport) -> Dict[str, Any]:
        rows = await self._query(QuerySpec(**self._filters(args)))
        return {"rows": [self._readable(row) for row in rows]}

    def _filters(self, args: Filters) -> Dict[str, Any]:
        return {**args.model_dump(), "categories": [stored for name in args.categories for stored in self._stored_categories(name)]}

    async def _query(self, spec: QuerySpec) -> List[Dict[str, Any]]:
        return await self._queries.execute(*build_query(spec, self._user_id, self._today))

    def _readable(self, row: Dict[str, Any]) -> Dict[str, Any]:
        out = {}
        for key, value in row.items():
            if key == "category":
                out[key] = value or NO_CATEGORY
            elif key in ("total", "average", "budget", "spent", "monthly_income"):
                out[key] = None if value is None else format_amount(value, row.get("currency"))
            elif key == "month":
                out[key] = f"{value:%Y-%m}"
            elif key != "currency":
                out[key] = value
        return out

