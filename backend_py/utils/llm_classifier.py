"""
LLM-based expense classification utility
"""

import os
import re
import json
import logging
from datetime import date
from typing import Any, Dict, Optional
from functools import lru_cache
from agno.agent import Agent
from agno.models.google import Gemini

logger = logging.getLogger(__name__)

# Get Gemini model from environment
GEMINI_MODEL = os.getenv("GEMINI_MODEL_BOT_EXPENSES", "gemini-2.5-flash")


@lru_cache(maxsize=1)
def get_agent() -> Agent:
    """Create and cache the LLM agent."""
    try:
        return Agent(
            model=Gemini(id=GEMINI_MODEL),
            markdown=True,
            telemetry=False,
        )
    except Exception as e:
        logger.error(f"Failed to initialize LLM agent: {e}")
        raise


def _get_prompt(text: str, today: date) -> str:
    """Builds the prompt for the LLM."""
    return f"""
        You are a helpful assistant that extracts structured information from a text.
        You will be given an expense text and you need to extract the following information:
        - Category (from the list below)
        - Amount (as a number, no currency symbol)
        - Datetime (ISO format if possible)
        - Description (short description of the expense)
        
        IMPORTANT: Today is {today.isoformat()} ({today.strftime('%A')}). Resolve relative dates ("ayer", "el lunes") from it. If the text mentions no date, use null.
        IMPORTANT: Classify the expense into a category, if the text does not contain an expense, you should return \"Uncategorized\".
        IMPORTANT: Most texts are from Apple Pay, some are from user plain text.
        IMPORTANT: If you cannot extract a value, use null for amount and datetime, and \"Uncategorized\" for category.
        
        ACCEPTED FORMATS AND VERBS:
        - The text can start with various verbs in Spanish or English: "transaccion", "gaste", "gasto", "compre", "compré", "comprar", "gastar", "spent", "bought", "purchase", etc.
        - The text can include categories marked with asterisks: "**categoria**" or "*categoria*"
        - The text can have amounts with currency symbols: "$20", "20$", "20 USD", etc.
        - The text can be in any order: verb, amount, category, description, date
        
        The categories are:
        - Food (includes groceries, supermarket, etc.)
        - Subscription (includes Netflix, Cursor, etc.)
        - Transport (includes Uber, train, bus, Bike, Bicing, etc.)
        - Housing (includes rent, mortgage, etc.)
        - Services (includes electricity, water, internet, etc.)
        - Health (includes gym, yoga, pharmacy, etc.)
        - Education (includes courses, etc.)
        - Technology (includes expenses in technology, etc.)
        - Shopping (includes Amazon, clothes, accesories, etc.)
        - Travel (includes flights, hotels, etc.)
        - Bar and restaurant (includes bars, restaurants, cafes, etc.)
        - Hobby (includes hobbies, socials, etc.)
        - Other (includes other expenses)

        The transaction text to classify is:
        {text}

        Return ONLY a valid JSON object in the following format (no explanation):
        
        Examples:
        - "Transaccion $45 en Lolo Bar 17/05/2025" → {{"category": "Bar and restaurant", "amount": 45, "datetime": "2025-05-17", "description": "Lolo bar"}}
        - "gaste $20 **Food**" → {{"category": "Food", "amount": 20, "datetime": null, "description": "Food expense"}}
        - "compre $50 en supermercado" → {{"category": "Food", "amount": 50, "datetime": null, "description": "supermercado"}}
        - "transaccion $20 **categoria**" → Extract the category from the asterisks or infer from context
        - "gasto $30 transporte" → {{"category": "Transport", "amount": 30, "datetime": null, "description": "transporte"}}
    """


def _extract_json(response: str) -> Dict[str, Any]:
    """Extracts and validates the JSON object from the LLM response."""
    match = re.search(r'\{[\s\S]*?\}', response)
    if not match:
        logger.warning("No JSON object found in LLM response.")
        return {"category": "Uncategorized", "amount": None, "datetime": None, "description": None}
    try:
        data = json.loads(match.group(0))
    except Exception as e:
        logger.warning(f"Failed to parse JSON from LLM response: {e}")
        return {"category": "Uncategorized", "amount": None, "datetime": None, "description": None}
    # Validate fields
    category = data.get("category", "Uncategorized")
    amount = data.get("amount")
    dt = data.get("datetime")
    description = data.get("description")
    if not isinstance(category, str):
        category = "Uncategorized"
    # Stricter type validation for amount
    if not (isinstance(amount, (int, float)) or (isinstance(amount, str) and amount.replace('.', '', 1).isdigit())):
        amount = None
    # Stricter type validation for datetime (basic ISO check)
    if not (isinstance(dt, str) and re.match(r"^\d{4}-\d{2}-\d{2}", dt)):
        dt = None
    if not isinstance(description, str):
        description = None
    return {"category": category, "amount": amount, "datetime": dt, "description": description}


def classify_expense(text: str, today: date) -> Dict[str, Any]:
    """
    Classifies an expense text using the LLM and returns a dict with category, amount, datetime, and description.
    
    Args:
        text: The expense text to classify
        today: Local date the message was sent
        
    Returns:
        Dictionary with keys: category, amount, datetime, description
    """
    prompt = _get_prompt(text, today)
    try:
        agent = get_agent()
        response = agent.run(prompt)

        if response.content is None:
            return {"category": "Uncategorized", "amount": None, "datetime": None, "description": None}
        
        logger.info(f"LLM Response: {response.content}")
        
        return _extract_json(response.content.strip())
    
    except Exception as e:
        logger.error(f"LLM classification failed: {e}")
        return {"category": "Uncategorized", "amount": None, "datetime": None, "description": None}

