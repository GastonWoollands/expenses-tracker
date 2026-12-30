"""
Turns a natural-language question into a validated QuerySpec.
"""

import json
import logging
from datetime import date
from typing import Any, Dict, List, Optional

from google.genai import types

from utils.gemini import get_gemini_client

from .config import LLM_MODEL, QUERY_PLANNER_PROMPT
from .query_spec import QuerySpec, UnsupportedQuestion

logger = logging.getLogger(__name__)


class QueryPlanner:
    async def plan(
        self,
        question: str,
        categories: List[str],
        today: date,
        history: Optional[List[Dict[str, Any]]] = None,
    ) -> QuerySpec:
        response = await get_gemini_client().aio.models.generate_content(
            model=LLM_MODEL,
            contents=json.dumps(
                {"history": (history or [])[-5:], "question": question}, ensure_ascii=False
            ),
            config=types.GenerateContentConfig(
                system_instruction=QUERY_PLANNER_PROMPT.format(
                    today=today.isoformat(),
                    weekday=today.strftime("%A"),
                    categories=json.dumps(categories, ensure_ascii=False),
                ),
                response_mime_type="application/json",
                response_json_schema=QuerySpec.model_json_schema(),
                temperature=0,
            ),
        )
        spec = QuerySpec.model_validate_json(response.text or "")
        # Names may differ only in case ("Food" and "food"): match every spelling.
        spellings: Dict[str, List[str]] = {}
        for name in categories:
            spellings.setdefault(name.lower(), []).append(name)
        unknown = [c for c in spec.categories if c.lower() not in spellings]
        if unknown:
            # Leaving it out would present a partial figure as the full answer.
            raise UnsupportedQuestion(f"No tienes ninguna categoría llamada {', '.join(unknown)}.")
        requested = dict.fromkeys(c.lower() for c in spec.categories)
        spec.categories = [name for key in requested for name in spellings[key]]
        logger.info("Planned query: operation=%s", spec.operation)
        return spec
