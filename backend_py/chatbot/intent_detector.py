"""
Intent detection for categorizing messages as queries or expense logging.
"""

import re
from typing import Literal

IntentType = Literal["query", "expense", "greeting", "unknown"]


class IntentDetector:
    """Detects user intent from message text."""

    # Wording that makes a message with a number a question ("gastos de más de 50€").
    QUESTION_PATTERNS = [
        r"[?¿]",
        r"\b(?:how much|how many|cu[aá]nt[oa]s?|cu[aá]l(?:es)?|which|what)\b",
        r"\bqué\b|^que\b",
        r"\b(?:show|mu[eé]stra(?:me)?|mostr[aá](?:me)?|dame|list(?:ar|ame)?)\b",
        r"\b(?:compar\w*|promedio|average|resumen|summary|desglose|breakdown|tendencia|trend)\b",
        r"^(?:mis |los |my )?(?:gastos|expenses)\b",
    ]

    EXPENSE_PATTERNS = [
        r"(?:spent|gasté|gaste)\s+\d+",
        r"\d+(?:\.\d{1,2})?\s*(?:€|eur|euros?|dollars?|\$|usd)",
        r"(?:€|\$)\s*\d+(?:\.\d{1,2})?",
        r"(?:paid|pagué|pague)\s+\d+",
        r"(?:bought|compré|compre)\s+",
        r"(?:cost|costó|costo)\s+\d+",
    ]

    GREETING_PATTERNS = [
        r"^(?:hi|hello|hey|hola|buenos?\s*(?:días?|tardes?|noches?))[\s!.,]*$",
        r"^(?:good\s+(?:morning|afternoon|evening))[\s!.,]*$",
    ]

    # Numbers that are dates or periods, not amounts.
    DATE_NUMBERS = re.compile(
        r"\b\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?\b"
        r"|\b\d{1,2}\s+de\s+(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|sep\w*|oct\w*|nov\w*|dic\w*)\b"
        r"|\b\d+\s+(?:d[ií]as?|semanas?|mes(?:es)?|años?|days?|weeks?|months?|years?)\b"
        r"|\b20\d{2}\b(?!\s*(?:€|\$|eur|usd))",
        re.IGNORECASE,
    )

    def __init__(self):
        self._question_compiled = [re.compile(p, re.IGNORECASE) for p in self.QUESTION_PATTERNS]
        self._expense_compiled = [re.compile(p, re.IGNORECASE) for p in self.EXPENSE_PATTERNS]
        self._greeting_compiled = [re.compile(p, re.IGNORECASE) for p in self.GREETING_PATTERNS]

    def detect(self, text: str) -> IntentType:
        """
        Classify a message: an amount without question wording is an expense;
        anything else that is not a greeting is treated as a question.
        """
        if not text or not text.strip():
            return "unknown"
        text = text.strip()

        if any(p.search(text) for p in self._greeting_compiled):
            return "greeting"

        looks_like_expense = any(
            p.search(text) for p in self._expense_compiled
        ) or self._has_amount_pattern(self.DATE_NUMBERS.sub(" ", text))
        return "expense" if looks_like_expense and not self.is_question(text) else "query"

    def is_question(self, text: str) -> bool:
        return any(p.search(text) for p in self._question_compiled)

    def _has_amount_pattern(self, text: str) -> bool:
        """Check if text contains an amount pattern that suggests expense logging."""
        amount_pattern = r"\d+(?:[.,]\d{1,2})?\s*(?:€|eur|usd|\$|dollars?|euros?)?|\b(?:€|\$)\s*\d+"
        return bool(re.search(amount_pattern, text, re.IGNORECASE))
