"""
Changes to the last expense: "no, eran 12", "es de salud", "borra".

The words decide whether a message may be a correction, so ordinary expenses need no
extra call to the model. The model only fills in a form; the code checks and applies it.
"""

import json
import re
from datetime import date
from typing import List, Literal, Optional

from google.genai import types
from pydantic import BaseModel, Field

from utils.gemini import get_gemini_client

from .config import CORRECTION_PROMPT, LLM_MODEL
from .intent_detector import IntentDetector

DELETE_WORDS = r"(?:b[oó]rra|elim[ií]na|qu[ií]ta|an[uú]la)(?:r|lo|rlo|melo)?"
JUST_DELETE = re.compile(
    rf"(?:no[,.]?\s+)?{DELETE_WORDS}(?:\s+(?:eso|(?:el\s+|ese\s+)?(?:[uú]ltimo\s+)?gasto|el\s+[uú]ltimo))?[\s.!]*",
    re.IGNORECASE,
)
MAYBE_CORRECTION = re.compile(
    rf"\s*(?:no|{DELETE_WORDS}|corr[ií]ge(?:lo)?|correcci[oó]n|c[aá]mbia(?:lo)?|ed[ií]ta(?:lo)?|modif[ií]ca(?:lo)?|"
    r"en realidad|perd[oó]n|me equivoqu[eé]|quise decir|mejor|p[oó]n(?:lo|le)|era|eran|fue|fueron|es|son)\b",
    re.IGNORECASE,
)
_intents = IntentDetector()


class Correction(BaseModel):
    action: Literal["update", "delete", "new_expense", "another_expense", "unclear"]
    amount: Optional[float] = Field(None, description="Only if it changes")
    category: Optional[str] = Field(None, description="Only if it changes: an exact name from the list")
    description: Optional[str] = Field(None, description="Only if it changes")
    day: Optional[date] = Field(None, description="Only if it changes")


def is_delete(text: str) -> bool:
    return bool(JUST_DELETE.fullmatch(text.strip()))


def may_be_correction(text: str) -> bool:
    return bool(MAYBE_CORRECTION.match(text)) and not _intents.is_question(text)


async def read_correction(text: str, expense: Optional[dict], categories: List[str], today: date) -> Correction:
    response = await get_gemini_client().aio.models.generate_content(
        model=LLM_MODEL,
        contents=json.dumps({"last_expense": expense, "message": text}, ensure_ascii=False),
        config=types.GenerateContentConfig(
            system_instruction=CORRECTION_PROMPT.format(
                today=today.isoformat(), weekday=today.strftime("%A"),
                categories=json.dumps(categories, ensure_ascii=False),
            ),
            response_mime_type="application/json",
            response_json_schema=Correction.model_json_schema(),
            temperature=0,
        ),
    )
    correction = Correction.model_validate_json(response.text or "")
    if correction.action == "update":
        names = {name.lower(): name for name in categories}
        category = correction.category and names.get(correction.category.lower())
        bad_category = correction.category and not category
        bad_amount = correction.amount is not None and correction.amount <= 0
        correction.category = category or None
        changes = (correction.amount, correction.category, correction.description, correction.day)
        # Applying half of what was asked would look as if all of it had been done.
        if bad_category or bad_amount or not any(changes):
            return Correction(action="unclear")
    return correction
