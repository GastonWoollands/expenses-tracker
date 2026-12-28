"""
Shared runtime settings.

Dates are stored in `transactions.occurred_at` as naive *local* calendar dates (the
web app writes `YYYY-MM-DDT00:00:00`), and every report reads them as they are. So
"today" must always be computed in the user's timezone, never in the server's.
"""

import os
from datetime import date, datetime
from typing import Optional
from zoneinfo import ZoneInfo

DEFAULT_CURRENCY = "EUR"

# Single-timezone for now; becomes a per-user column when more users are onboarded.
APP_TIMEZONE = ZoneInfo(os.getenv("APP_TIMEZONE", "Europe/Madrid"))

GRAPH_API_VERSION = os.getenv("WHATSAPP_GRAPH_API_VERSION", "v26.0")


def local_now() -> datetime:
    return datetime.now(APP_TIMEZONE)


def local_date_from_epoch(epoch: Optional[str]) -> date:
    """Local calendar date of a WhatsApp `timestamp` (Unix seconds, sent as text)."""
    try:
        return datetime.fromtimestamp(int(epoch), APP_TIMEZONE).date()
    except (TypeError, ValueError, OverflowError, OSError):
        return local_now().date()
