"""
Main chatbot service orchestrating all components.
"""

import logging
from typing import Optional, List, Dict, Any
from dataclasses import dataclass, field

from config.settings import local_now

from .intent_detector import IntentDetector, IntentType
from .query_planner import QueryPlanner
from .query_spec import UnsupportedQuestion, build_query
from .query_executor import QueryExecutor
from .response_formatter import ResponseFormatter

logger = logging.getLogger(__name__)

MAX_MESSAGE_LENGTH = 1000


@dataclass
class ChatResponse:
    """Response from chatbot service."""

    answer: str = ""
    intent: IntentType = "unknown"
    should_log_expense: bool = False
    data: Optional[List[Dict[str, Any]]] = None
    error: Optional[str] = None

    @property
    def is_final(self) -> bool:
        """The answer is all there is to send: do not go on to log an expense."""
        return self.intent in ("query", "greeting") or self.error is not None


class ChatbotService:
    """Main service for expense query chatbot."""

    GREETING_RESPONSE = (
        "¡Hola! Escríbeme un gasto y lo apunto: «8,40 farmacia» o «ayer 23 € cena».\n\n"
        "También puedes preguntarme:\n"
        "- ¿Cuánto he gastado este mes?\n"
        "- ¿En qué gasto más?\n"
        "- Compara este mes con el anterior"
    )

    def __init__(self, neon_client=None):
        self.intent_detector = IntentDetector()
        self.planner = QueryPlanner()
        self.formatter = ResponseFormatter()

        if neon_client:
            self.executor = QueryExecutor(neon_client)
        else:
            self.executor = None

        self._neon_client = neon_client

    def _get_executor(self):
        """Lazy initialization of executor."""
        if self.executor is None:
            from database.neon_client import get_neon

            self._neon_client = get_neon()
            self.executor = QueryExecutor(self._neon_client)
        return self.executor

    async def category_names(self, user_id: str) -> List[str]:
        return await self._get_executor().category_names(user_id)

    async def process_message(
        self,
        text: str,
        user_id: str,
        history: Optional[List[Dict[str, Any]]] = None,
    ) -> ChatResponse:
        """
        Process a user message and return appropriate response.

        Args:
            text: User's message text
            user_id: User ID for data filtering
            history: Optional conversation history

        Returns:
            ChatResponse with answer or intent
        """
        if not text or not text.strip():
            return ChatResponse(
                answer="Escríbeme un gasto o una pregunta.",
                intent="unknown",
            )

        text = text.strip()
        logger.info(f"Processing message for user {user_id[:8]}...")

        if len(text) > MAX_MESSAGE_LENGTH:
            return ChatResponse(
                answer="Ese mensaje es demasiado largo. Escríbeme uno más corto.",
                intent="unknown",
                error="Message too long",
            )

        intent = self.intent_detector.detect(text)
        logger.info(f"Detected intent: {intent}")

        if intent == "greeting":
            return ChatResponse(
                answer=self.GREETING_RESPONSE,
                intent="greeting",
            )

        if intent == "expense":
            return ChatResponse(
                answer="",
                intent="expense",
                should_log_expense=True,
            )

        if intent == "unknown":
            return ChatResponse(
                answer="No te he entendido. Puedes:\n"
                "- Apuntar un gasto: «8,40 farmacia»\n"
                "- Preguntar: «¿Cuánto he gastado este mes?»",
                intent="unknown",
            )

        return await self._handle_query(text, user_id, history)

    async def _handle_query(
        self,
        question: str,
        user_id: str,
        history: Optional[List[Dict[str, Any]]] = None,
    ) -> ChatResponse:
        """Handle a query intent."""
        try:
            executor = self._get_executor()
            today = local_now().date()
            spec = await self.planner.plan(
                question, await executor.category_names(user_id), today, history
            )
            sql, args = build_query(spec, user_id, today)
            results = await executor.execute(sql, args)
            answer = await self.formatter.format(results, question)

            return ChatResponse(answer=answer, intent="query", data=results)

        except UnsupportedQuestion as e:
            return ChatResponse(answer=str(e), intent="query")
        except TimeoutError:
            return ChatResponse(
                answer="He tardado demasiado en buscarlo. Prueba con una pregunta más sencilla.",
                intent="query",
                error="Query timeout",
            )
        except Exception:
            logger.exception("Error processing query")
            return ChatResponse(
                answer="No he podido responder a eso. Vuelve a preguntármelo en un momento.",
                intent="query",
                error="Query failed",
            )


chatbot_service: Optional[ChatbotService] = None


def get_chatbot_service() -> ChatbotService:
    """Get or create chatbot service instance."""
    global chatbot_service
    if chatbot_service is None:
        chatbot_service = ChatbotService()
    return chatbot_service
