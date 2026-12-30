"""
Format query results into natural language responses.
"""

import logging
import json
from typing import List, Dict, Any, Optional
from datetime import datetime, date
from decimal import Decimal

from google.genai import types

from utils.gemini import get_gemini_client
from utils.spanish import format_amount, format_category

from .config import RESPONSE_FORMAT_PROMPT, LLM_MODEL

logger = logging.getLogger(__name__)

LABELS = {
    "occurred_at": "Fecha", "month": "Mes", "category": "Categoría", "description": "Descripción", "amount": "Importe",
    "currency": "Moneda", "total": "Total", "count": "Gastos", "budget": "Presupuesto", "spent": "Gastado",
}


class ResponseFormatter:
    """Formats query results into natural language."""

    async def format(
        self,
        results: List[Dict[str, Any]],
        question: str,
    ) -> str:
        """
        Format query results into natural language.

        Args:
            results: Query results
            question: Original user question

        Returns:
            Natural language response
        """
        if not results:
            return "No he encontrado nada que coincida con eso."

        results = [{**r, "category": format_category(r["category"])} if "category" in r else r for r in results]
        figure = self._format_figure(results)
        if figure:
            return figure

        try:
            serializable_results = self._make_serializable(results[:20])
            results_json = json.dumps(serializable_results, indent=2, ensure_ascii=False)

            prompt = RESPONSE_FORMAT_PROMPT.format(
                question=question,
                results=results_json,
            )

            response = await get_gemini_client().aio.models.generate_content(
                model=LLM_MODEL,
                contents=prompt,
                config=types.GenerateContentConfig(temperature=0.3),
            )
            formatted = (response.text or "").strip()
            if not formatted:
                return self._fallback_format(results, question)

            if len(results) > 20:
                formatted += f"\n\n(Los 20 primeros de {len(results)})"

            return formatted

        except Exception as e:
            logger.error(f"Error formatting response with LLM: {e}")
            return self._fallback_format(results, question)

    def _format_figure(self, results: List[Dict[str, Any]]) -> Optional[str]:
        """Format a plain figure (one row per currency) without calling the LLM."""
        fields = set(results[0]) - {"currency"}
        if fields == {"count"}:
            n = results[0]["count"]
            return f"{n} movimiento" if n == 1 else f"{n} movimientos"
        for field in ("total", "average", "monthly_income"):
            if fields == {field}:
                text = " + ".join(format_amount(r[field], r.get("currency")) for r in results)
                return f"{text} de media" if field == "average" else text
        return None

    def _fallback_format(self, results: List[Dict[str, Any]], question: str) -> str:
        """Simple fallback formatting without LLM."""
        if len(results) == 1:
            return "\n".join(
                f"{LABELS[key]}: {self._format_value(value, results[0].get('currency'))}"
                for key, value in results[0].items()
                if value is not None and key in LABELS and key != "currency"
            )

        lines = []
        for i, row in enumerate(results[:10], 1):
            parts = []
            for key, value in row.items():
                if value is not None and key not in ["id", "user_id", "account_id", "category_id", "currency"]:
                    parts.append(self._format_value(value, row.get("currency")))
            if parts:
                lines.append(f"{i}. {' | '.join(parts)}")

        if len(results) > 10:
            lines.append(f"\n… y {len(results) - 10} más")

        return "\n".join(lines) if lines else "No he encontrado nada."

    def _format_value(self, value: Any, currency: Optional[str] = None) -> str:
        """Format a single value for display."""
        if isinstance(value, (datetime, date)):
            return value.strftime("%d/%m/%Y")
        if isinstance(value, Decimal):
            return format_amount(value, currency)
        if isinstance(value, float):
            if value == int(value):
                return str(int(value))
            return f"{value:.2f}"
        return str(value)

    def _make_serializable(self, results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Convert results to JSON-serializable format."""
        serializable = []
        for row in results:
            new_row = {}
            for key, value in row.items():
                if key in ["id", "user_id", "account_id", "category_id"]:
                    continue
                if isinstance(value, (datetime, date)):
                    new_row[key] = value.isoformat()
                elif isinstance(value, Decimal):
                    new_row[key] = float(value)
                else:
                    new_row[key] = value
            serializable.append(new_row)
        return serializable
