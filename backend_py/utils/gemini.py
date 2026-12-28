"""
Shared Gemini client, created on first use so that a missing key only affects
the features that need it.
"""

from functools import lru_cache

from google import genai


@lru_cache(maxsize=1)
def get_gemini_client() -> genai.Client:
    return genai.Client()
