"""
WhatsApp webhook router.

Served on `/webhook` (the URL registered in Meta) and `/whatsapp/webhook`.
"""

import hashlib
import hmac
import json
import logging
import os
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from fastapi.responses import PlainTextResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from services.whatsapp_service import whatsapp_service

logger = logging.getLogger(__name__)

router = APIRouter(tags=["whatsapp"])
security = HTTPBearer(auto_error=False)


class DirectMessage(BaseModel):
    """Model for direct API message"""
    from_number: str
    message: str


def _same(received: str, expected: str) -> bool:
    return hmac.compare_digest(received.encode(), expected.encode())


def is_valid_signature(raw_body: bytes, header: Optional[str], app_secret: str) -> bool:
    """Check Meta's `X-Hub-Signature-256` header against the raw request body."""
    if not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return _same(header[len("sha256="):], expected)


async def verified_body(request: Request) -> bytes:
    """Return the raw body only if Meta signed it. Never skipped when unconfigured."""
    app_secret = os.getenv("WHATSAPP_APP_SECRET")
    if not app_secret:
        logger.critical("WHATSAPP_APP_SECRET is not set: rejecting all WhatsApp messages")
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Webhook not configured")
    raw_body = await request.body()
    if not is_valid_signature(raw_body, request.headers.get("X-Hub-Signature-256"), app_secret):
        logger.warning("Rejected webhook with missing or invalid signature")
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Invalid signature")
    return raw_body


async def verify_api_token(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
) -> None:
    api_token = os.getenv("API_TOKEN")
    if not api_token:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Endpoint not configured")
    if not credentials or not _same(credentials.credentials, api_token):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or missing API token")


@router.get("/webhook")
@router.get("/whatsapp/webhook")
async def whatsapp_verify(request: Request):
    """Webhook subscription handshake"""
    params = request.query_params
    expected = os.getenv("WHATSAPP_VERIFY_TOKEN")
    token = params.get("hub.verify_token")
    if params.get("hub.mode") == "subscribe" and expected and token and _same(token, expected):
        return PlainTextResponse(params.get("hub.challenge", ""))
    logger.warning("WhatsApp verification failed")
    raise HTTPException(status.HTTP_403_FORBIDDEN, "Verification failed")


def messages_in(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [
        message
        for entry in data.get("entry", [])
        for change in entry.get("changes", [])
        for message in change.get("value", {}).get("messages", [])
    ]


@router.post("/webhook")
@router.post("/whatsapp/webhook")
async def whatsapp_webhook(
    background_tasks: BackgroundTasks, raw_body: bytes = Depends(verified_body)
):
    """Store the messages and answer 200. If they cannot be stored, the error makes Meta send them again."""
    try:
        data = json.loads(raw_body)
    except ValueError:
        return {"status": "ignored", "detail": "invalid json"}
    if not isinstance(data, dict) or data.get("object") != "whatsapp_business_account":
        return {"status": "ignored"}
    for message in messages_in(data):
        stranger = await whatsapp_service.receive(message)
        if stranger:
            background_tasks.add_task(whatsapp_service.reply_to_stranger, stranger)
    return {"status": "ok"}


@router.post("/whatsapp/send_message", dependencies=[Depends(verify_api_token)])
async def send_message(data: DirectMessage):
    """Put a message in the queue as if the user had written it. The reply goes to their WhatsApp."""
    stranger = await whatsapp_service.receive(
        {"from": data.from_number, "type": "text", "text": {"body": data.message}}, signed=False
    )
    if stranger:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That number is not connected")
    return {"status": "ok"}
