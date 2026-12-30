"""
Thin client for the WhatsApp Cloud API (Meta Graph API).
"""

import logging
import os
import re
from typing import Any, Dict, Optional

import httpx

from config.settings import GRAPH_API_VERSION

logger = logging.getLogger(__name__)

GRAPH_BASE_URL = f"https://graph.facebook.com/{GRAPH_API_VERSION}"
AUTH_ERROR_CODE = 190


class WhatsAppApiError(Exception):
    """Meta rejected a request. Carries the reason, not only the HTTP status."""

    def __init__(self, status: int, error: Optional[Dict[str, Any]] = None):
        error = error or {}
        self.status = status
        self.code = error.get("code")
        self.subcode = error.get("error_subcode")
        self.reason = error.get("message") or "no error detail returned"
        self.trace_id = error.get("fbtrace_id")
        super().__init__(
            f"HTTP {status} code={self.code} subcode={self.subcode} "
            f"trace={self.trace_id}: {self.reason}"
        )

    @property
    def is_auth_error(self) -> bool:
        return self.status == 401 or self.code == AUTH_ERROR_CODE

    @property
    def is_temporary(self) -> bool:
        """Whether trying again can work. A new token can be set meanwhile."""
        return self.status >= 500 or self.status in (408, 429) or self.is_auth_error


def _raise_for_error(response: httpx.Response) -> None:
    if response.is_success:
        return
    error = None
    try:
        body = response.json()
        if isinstance(body, dict) and isinstance(body.get("error"), dict):
            error = body["error"]
    except ValueError:
        pass
    raise WhatsAppApiError(response.status_code, error)


class WhatsAppClient:
    def __init__(
        self,
        access_token: Optional[str] = None,
        phone_number_id: Optional[str] = None,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ):
        self._token = access_token or os.getenv("WHATSAPP_ACCESS_TOKEN")
        self._phone_number_id = phone_number_id or os.getenv("WHATSAPP_PHONE_NUMBER_ID")
        self._transport = transport
        self._display_number: Optional[str] = None

    def _http(self, timeout: float) -> httpx.AsyncClient:
        if not self._token:
            raise RuntimeError("WHATSAPP_ACCESS_TOKEN is not set")
        return httpx.AsyncClient(
            timeout=timeout,
            transport=self._transport,
            headers={"Authorization": f"Bearer {self._token}"},
        )

    async def display_number(self) -> str:
        """The bot's own number, digits only, for wa.me links."""
        if not self._display_number:
            async with self._http(10.0) as http:
                response = await http.get(
                    f"{GRAPH_BASE_URL}/{self._phone_number_id}", params={"fields": "display_phone_number"}
                )
            _raise_for_error(response)
            self._display_number = re.sub(r"\D", "", response.json()["display_phone_number"])
        return self._display_number

    async def send_text(self, to_number: str, text: str) -> None:
        if not self._phone_number_id:
            raise RuntimeError("WHATSAPP_PHONE_NUMBER_ID is not set")
        async with self._http(10.0) as http:
            response = await http.post(
                f"{GRAPH_BASE_URL}/{self._phone_number_id}/messages",
                json={
                    "messaging_product": "whatsapp",
                    "to": to_number,
                    "type": "text",
                    "text": {"body": text},
                },
            )
        _raise_for_error(response)

    async def download_media(self, media_id: str) -> bytes:
        async with self._http(60.0) as http:
            metadata = await http.get(f"{GRAPH_BASE_URL}/{media_id}")
            _raise_for_error(metadata)
            media = await http.get(metadata.json()["url"])
            _raise_for_error(media)
            return media.content
