"""
Opt-in check of the expense classifier against the real model (costs a few API calls).
Needs GOOGLE_API_KEY. Never touches the database.

    python evals/expense_classifier.py
"""

import logging
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from utils.llm_classifier import GEMINI_MODEL, classify_expense  # noqa: E402

TODAY = date(2026, 12, 28)  # Monday
# text, amount, accepted categories, date
CASES = [
    ("Gaste $9 en uber", 9, {"Transport"}, None),
    ("gaste $35 en regalo cumpleaños", 35, {"Shopping", "Other"}, None),
    ("gaste $5.5 en servicio railway", 5.5, {"Services", "Technology", "Subscription"}, None),
    ("Gaste $30 en servicio gas", 30, {"Services"}, None),
    ("Gaste $22 en cena", 22, {"Bar and restaurant"}, None),
    ("Gaste $60 en gasolina", 60, {"Transport"}, None),
    ("Gaste $4 en bar", 4, {"Bar and restaurant"}, None),
    ("gaste $11.50", 11.5, {"Other", "Uncategorized"}, None),
    ("Gaste $27 en supermercado", 27, {"Food"}, None),
    ("Gaste $20 en suscripción Claude", 20, {"Subscription"}, None),
    ("ayer gasté 20 en taxi", 20, {"Transport"}, "2026-12-27"),
    ("el sábado gasté 30 en farmacia", 30, {"Health"}, "2026-12-26"),
    ("Transaccion $45 en Lolo Bar 17/05/2026", 45, {"Bar and restaurant"}, "2026-05-17"),
]


def check(case):
    text, amount, categories, day = case
    got = classify_expense(text, TODAY)
    got_day = (got["datetime"] or "")[:10] or None
    ok = got["amount"] is not None and float(got["amount"]) == amount
    return ok and got["category"] in categories and got_day == day, text, got


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    with ThreadPoolExecutor(5) as pool:
        results = list(pool.map(check, CASES))
    for ok, text, got in results:
        print("ok  " if ok else "FAIL", text, "->", got["category"], got["amount"], got["datetime"])
    passed = sum(ok for ok, _, _ in results)
    print(f"{GEMINI_MODEL}: {passed}/{len(results)}")
    sys.exit(passed != len(results))
