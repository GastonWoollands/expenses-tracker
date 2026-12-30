"""
The agent: a model that decides which tools to use, sees their results, and answers.
"""

import asyncio
import json
import logging
import os
from collections import defaultdict
from datetime import date
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from config.categories import BOT_CATEGORIES
from config.settings import local_now
from services.expense_service import ExpenseService
from utils.gemini import get_gemini_client

from .memory import Memory
from .prompt import INSTRUCTIONS, READ_ONLY, VOICE
from .query_executor import QueryExecutor
from .query_spec import QuerySpec, build_query
from .tools import Toolbox

logger = logging.getLogger(__name__)

MODEL = os.getenv("GEMINI_MODEL_AGENT", "gemini-3.5-flash-lite")
THINKING = os.getenv("GEMINI_THINKING_AGENT", "minimal")
MAX_STEPS = 6
MAX_SECONDS = 60
MAX_MESSAGE_LENGTH = 1000
RECENT_EXPENSES = 5

TOO_LONG = "Ese mensaje es demasiado largo. Escríbeme uno más corto."
FAILED = "No he podido hacerlo y no he guardado nada. Vuelve a enviármelo en un momento."
UNFINISHED = "No he podido terminar: si pedías algo más, vuelve a enviarme solo eso."
UNCERTAIN = "Algo ha fallado a mitad y no sé si se ha guardado. Mira tus gastos antes de repetirlo."


class Answer(BaseModel):
    """What the model returns. The changes are told by the code, from what the tools really did."""
    message: str = Field(description="What the user needs to know besides the changes made. Empty if there is nothing else")
    announces_change: bool = Field(
        description="True if the message says that an expense has been written down, changed, deleted or restored now"
    )
    asks_to_choose: List[str] = Field(description="Refs of the expenses the message asks the user to choose from, or empty. The app lists them below the message")


ANSWER_FORMAT = {"type": "text", "mime_type": "application/json", "schema": Answer.model_json_schema()}
CHECK = (
    "<check>These are all the changes made for this message, and the user is already going to read them: {receipts}. "
    "If the user asked for another one, call the tool now or say why it was not done. "
    "Write only what those lines do not say, without announcing changes; an empty message is fine.</check>"
)


def _text(kind: str, text: str) -> Dict[str, Any]:
    return {"type": kind, "content": [{"type": "text", "text": text}]}


class ExpenseAgent:
    def __init__(self, neon: Any = None):
        self._neon = neon
        self._turn: Dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    def _database(self) -> Any:
        if self._neon is None:
            from database.neon_client import get_neon

            self._neon = get_neon()
        return self._neon

    async def reply(
        self, user_id: str, message: str, sent_on: Optional[date] = None, voice: bool = False, can_write: bool = True
    ) -> str:
        """Do what the message asks and return the answer. Never raises."""
        message = message.strip()
        if len(message) > MAX_MESSAGE_LENGTH:
            return TOO_LONG
        # One message at a time, so that a correction sees the expense it corrects.
        async with self._turn[user_id]:
            return await self._reply(user_id, message, sent_on, voice, can_write)

    async def _reply(self, user_id: str, message: str, sent_on: Optional[date], voice: bool, can_write: bool) -> str:
        toolbox: Optional[Toolbox] = None
        memory: Dict[str, List[Any]] = {"turns": [], "changes": [], "asked": []}
        answer: Optional[Answer] = None
        now = local_now()
        try:
            async with asyncio.timeout(MAX_SECONDS):
                neon = self._database()
                today = sent_on or now.date()
                queries = QueryExecutor(neon)
                expenses = ExpenseService()
                expenses.neon = neon
                memory = await Memory(neon).load(user_id, now)
                toolbox = Toolbox(
                    user_id, expenses, queries, await queries.category_names(user_id), today, now.date(), can_write,
                    asked=memory["asked"], said=[*(turn["user"] for turn in memory["turns"]), message],
                )
                context = await self._context(user_id, toolbox, queries, memory["changes"])
                answer = await self._run(toolbox, memory["turns"], context, message, voice, today, can_write)
        except Exception as e:
            logger.error("Agent failed: %s", type(e).__name__)

        told = self._told(answer, toolbox)
        if toolbox:
            at = now.isoformat()
            memory["turns"].append({
                "at": at, "day": today.isoformat(), "user": message, "receipts": toolbox.receipts,
                "message": "\n".join([answer.message, *toolbox.options(answer.asks_to_choose)]).strip() if answer else UNFINISHED if toolbox.receipts else told,
            })
            memory["changes"].extend({**change, "at": at} for change in toolbox.changes)
            if answer and can_write:  # otherwise the question is still waiting for its answer
                memory["asked"] = toolbox.doubtful
            try:
                await Memory(self._database()).save(user_id, memory)
            except Exception as e:
                logger.error("Agent memory not saved: %s", type(e).__name__)
        return told

    @staticmethod
    def _told(answer: Optional[Answer], toolbox: Optional[Toolbox]) -> str:
        """The changes, as they are in the database, and then what the model adds."""
        lines = list(toolbox.receipts) if toolbox else []
        if toolbox and toolbox.uncertain:
            lines.append(UNCERTAIN)
        elif lines and not answer:
            lines.append(UNFINISHED)
        if answer and answer.message:
            lines.append("\n".join([answer.message, *toolbox.options(answer.asks_to_choose)]))
        return "\n\n".join(lines) or FAILED

    async def _context(
        self, user_id: str, toolbox: Toolbox, queries: QueryExecutor, changes: List[Dict[str, Any]]
    ) -> str:
        rows = await queries.execute(
            "SELECT t.id, t.amount, t.currency, t.description, t.occurred_at, c.name AS category "
            "FROM active_transactions t LEFT JOIN categories c ON c.id = t.category_id "
            "WHERE t.user_id = $1 AND t.type = 'expense' AND t.recurring_id IS NULL "
            f"ORDER BY t.created_at DESC LIMIT {RECENT_EXPENSES}",
            [user_id],
        )
        # The references are new in each message, so those of the memory are written again.
        recent_changes = []
        for change in changes:
            ref = toolbox.ref_for(change["id"])
            shown = {"action": change["action"]}
            for moment in ("before", "expense"):
                if moment in change:
                    shown[moment] = {**change[moment], "ref": ref}
                    shown[moment].pop("day_in_words")  # "hoy" was written on another day
            recent_changes.append(shown)
        context = {
            "latest_expenses_newest_first": [toolbox.view_row(row) for row in rows],
            "changes_in_this_conversation_oldest_first": recent_changes,
            "you_asked_the_user_to_choose_between": await toolbox.view_asked(),
        }
        return json.dumps(context, ensure_ascii=False)

    async def _run(
        self, toolbox: Toolbox, turns: List[Dict[str, str]], context: str, message: str,
        voice: bool, today: date, can_write: bool,
    ) -> Optional[Answer]:
        """The answer of the model, or None if it did not finish."""
        steps: List[Dict[str, Any]] = []
        for turn in turns:
            made = "\n".join(turn["receipts"]) or "none"
            steps.append(
                _text("user_input", f"<written_on>{turn['day']}</written_on>\n<message>{turn['user']}</message>\n"
                                    f"<changes_made>{made}</changes_made>")
            )
            if turn["message"]:
                steps.append(_text("model_output", turn["message"]))
        note = f"\n{VOICE}" if voice else ""
        steps.append(_text("user_input", f"<context>{context}</context>{note}\n<message>{message}</message>"))
        instructions = INSTRUCTIONS.format(
            today=today.isoformat(), weekday=today.strftime("%A"), categories="\n".join(f"- {name} ({what})" for name, what in BOT_CATEGORIES.items()),
            mode="" if can_write else f"{READ_ONLY}\n",
        )

        checked = False
        for _ in range(MAX_STEPS):
            interaction = await get_gemini_client().aio.interactions.create(
                model=MODEL,
                input=steps,
                system_instruction=instructions,
                tools=toolbox.declarations(),
                response_format=ANSWER_FORMAT,
                generation_config={"thinking_level": THINKING},
                store=False,  # Google does not keep the conversation
            )
            # Returned exactly as received: the model needs its own reasoning back.
            steps += [step.model_dump() for step in interaction.steps]
            calls = [step for step in interaction.steps if step.type == "function_call"]
            if not calls:
                answer = Answer.model_validate_json(interaction.output_text or "")
                answer.message = answer.message.strip().replace("**", "*")  # how WhatsApp writes bold
                silent = not answer.message and (toolbox.rejected or not toolbox.receipts)
                if not answer.announces_change and not silent:
                    toolbox.ask(answer.asks_to_choose)
                    return answer
                if checked:  # it still announces something, or has nothing to add
                    if answer.announces_change:
                        answer = answer.model_copy(update={"message": "", "announces_change": False})
                    return answer if toolbox.receipts else None
                checked = True
                steps.append(_text("user_input", CHECK.format(receipts=" ".join(toolbox.receipts) or "none")))
            pending, done = toolbox.rejected, len(toolbox.receipts)
            toolbox.rejected = False
            for call in calls:
                result = await toolbox.call(call.name, call.arguments)
                steps.append({
                    "type": "function_result", "name": call.name, "call_id": call.id, "is_error": "error" in result,
                    "result": [{"type": "text", "text": json.dumps(result, ensure_ascii=False, default=str)}],
                })
            # What was rejected before is settled if the model has now managed to do it.
            toolbox.rejected |= pending and len(toolbox.receipts) == done
        logger.error("Agent stopped after %d steps", MAX_STEPS)
        return None


expense_agent = ExpenseAgent()
