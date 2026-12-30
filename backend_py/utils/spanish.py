"""How amounts, days and categories are written in the bot's replies."""

from datetime import date, timedelta
from typing import Any, Optional

from config.settings import DEFAULT_CURRENCY

SYMBOLS = {"EUR": "€", "USD": "$", "GBP": "£"}
MONTHS = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
          "agosto", "septiembre", "octubre", "noviembre", "diciembre")

# The shared categories are stored in English. Names not listed here are the user's own.
CATEGORIES = {
    "Food": "Comida", "Subscription": "Suscripciones", "Transport": "Transporte", "Housing": "Vivienda",
    "Services": "Servicios", "Health": "Salud", "Education": "Educación", "Technology": "Tecnología",
    "Shopping": "Compras", "Travel": "Viajes", "Bar and restaurant": "Bares y restaurantes",
    "Hobby": "Ocio y aficiones", "Other": "Otros", "Personal Care": "Cuidado personal", "Insurance": "Seguros",
    "Banking": "Banco", "Vehicle Maintenance": "Mantenimiento del coche", "Home Improvement": "Hogar",
    "Entertainment": "Entretenimiento", "Business": "Trabajo", "Family": "Familia", "Medical": "Médico",
    "Fitness": "Deporte", "Legal": "Legal", "Emergency": "Emergencias", "Fees": "Comisiones",
    "Memberships": "Cuotas de socio", "Uncategorized": "Sin categoría",
}


def format_amount(value: Any, currency: Optional[str] = None) -> str:
    """1234.5 -> "1.234,50 €"."""
    currency = currency or DEFAULT_CURRENCY
    number = f"{float(value):,.2f}".translate(str.maketrans(",.", ".,"))
    return f"{number} {SYMBOLS.get(currency, currency)}"


def format_day(day: date, today: date) -> str:
    if day == today:
        return "hoy"
    if day == today - timedelta(days=1):
        return "ayer"
    text = f"{day.day} de {MONTHS[day.month - 1]}"
    return text if day.year == today.year else f"{text} de {day.year}"


def format_category(name: Optional[str]) -> str:
    return CATEGORIES.get(name, name) if name else CATEGORIES["Uncategorized"]
