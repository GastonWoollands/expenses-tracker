"""
Shared Gemini client, created on first use so that a missing key only affects
the features that need it.
"""

from functools import lru_cache

from google import genai
from google.genai import types

HTTP_OPTIONS = types.HttpOptions(
    timeout=30_000,  # milliseconds
    # Without this the SDK makes a single attempt, and Gemini does return 503 when overloaded.
    retry_options=types.HttpRetryOptions(
        attempts=3,
        initial_delay=0.5,
        max_delay=4.0,
        http_status_codes=[408, 429, 500, 502, 503, 504],
    ),
)


@lru_cache(maxsize=1)
def get_gemini_client() -> genai.Client:
    return genai.Client(http_options=HTTP_OPTIONS)
