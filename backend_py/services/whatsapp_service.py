"""
What Guita does with a WhatsApp message. The queue (services/inbox.py) decides when.
"""

import asyncio
import logging
from collections import defaultdict
from datetime import datetime, timedelta
from textwrap import shorten
from typing import Any, Dict, List, Optional

from agent.service import expense_agent
from config.settings import APP_TIMEZONE, local_time_from_epoch
from services.access_service import AccessService, link_code_in
from services.inbox import Inbox
from services.whatsapp_client import WhatsAppApiError, WhatsAppClient
from utils.audio_transcription import transcribe_audio_bytes

logger = logging.getLogger(__name__)

MAX_TEXT = 4096  # WhatsApp rejects longer ones
MAX_HEARD = 300
MAX_STRANGER_REPLIES = 5
stranger_replies: Dict[str, List[datetime]] = defaultdict(list)


STRANGER = (
    "No he guardado este mensaje: tu número no está conectado a Guita.\n\n"
    "Si tienes invitación, entra en la web y abre «WhatsApp» en el menú."
)
WRONG_CODE = "Ese código no vale o ha caducado. Pide otro en la web y envíame el mensaje nuevo."
NOT_HEARD = "No he entendido la nota de voz. Vuelve a enviarla o escríbeme el gasto."


class WhatsAppService:
    def __init__(self, neon: Any = None):
        self.client = WhatsAppClient()
        self.access = AccessService(neon)
        self.inbox = Inbox(self, neon)
        self._transcribing = asyncio.Semaphore(1)  # each one takes a whole CPU

    async def receive(self, message: Dict[str, Any], signed: bool = True) -> Optional[str]:
        """
        Put a message in the queue. Raises if it cannot be stored, so that Meta sends it again.

        What strangers write is not stored: the number to tell that they are not connected is returned.
        """
        sender, kind = message.get("from"), message.get("type")
        payload: Dict[str, Any] = {"from": sender}
        if kind == "text":
            payload["text"] = (message.get("text") or {}).get("body") or ""
            if not payload["text"].strip():
                return None
            # Only a message signed by Meta proves who is writing.
            code = link_code_in(payload["text"]) if signed else None
            if code:
                kind, payload = "link", {"from": sender, "code": code}
        elif kind in ("audio", "voice"):
            kind, payload["media"] = "audio", (message.get("audio") or message.get("voice") or {}).get("id")
        else:
            logger.info("Ignoring unsupported message type: %s", kind)
            return None

        user_id = None if kind == "link" else await self.access.user_by_phone(sender)
        # What is written just after the code waits for its turn, and by then the number is connected.
        if kind != "link" and not user_id and not await self.inbox.is_connecting(sender):
            logger.warning("Message from a number that is not connected")
            return sender
        await self.inbox.add(
            message.get("id") if signed else None, kind, payload, local_time_from_epoch(message.get("timestamp")), user_id
        )
        return None

    async def reply_to_stranger(self, number: str) -> None:
        if self._may_reply_to_stranger(number):
            try:
                await self.send(number, STRANGER)
            except Exception:
                logger.warning("A stranger was not answered")

    def _may_reply_to_stranger(self, phone_number: str) -> bool:
        """Anyone can write to the bot and every reply costs money: a few per number and hour."""
        since = datetime.now() - timedelta(hours=1)
        for number, times in list(stranger_replies.items()):
            stranger_replies[number] = [t for t in times if t > since]
            if not stranger_replies[number]:
                del stranger_replies[number]
        if len(stranger_replies[phone_number]) >= MAX_STRANGER_REPLIES:
            return False
        stranger_replies[phone_number].append(datetime.now())
        return True

    # What the queue calls ------------------------------------------------------

    async def prepare(self, message: Dict[str, Any]) -> Dict[str, Any]:
        """The payload with the voice note transcribed. It is kept, so a retry does not repeat it."""
        payload = message["payload"]
        if message["kind"] != "audio" or "heard" in payload:
            return payload
        if not payload["media"]:
            return {**payload, "heard": ""}
        try:
            audio = await self.client.download_media(payload["media"])
        except WhatsAppApiError as e:
            if e.is_temporary:
                raise
            logger.error("Voice note not available: %s", e)
            return {**payload, "heard": ""}
        try:
            async with self._transcribing:
                heard = await asyncio.to_thread(transcribe_audio_bytes, audio)
        except ValueError:  # nobody speaks
            return {**payload, "heard": ""}
        return {**payload, "heard": heard.text.strip(), "unclear": heard.is_low_confidence}

    async def answer(self, message: Dict[str, Any], db: Any) -> Optional[str]:
        """
        Do what the message asks, inside the transaction `db`, and return the reply.
        Raises if it could not be done: then nothing is saved and it is tried again.
        """
        payload = message["payload"]
        access = AccessService(db)
        if message["kind"] == "link":
            return await self._link_phone(access, payload["from"], payload["code"])

        user_id = await access.user_by_phone(payload["from"])
        if not user_id:  # access was taken away meanwhile
            return STRANGER
        sent_on = message["sent_at"].astimezone(APP_TIMEZONE).date()
        if message["kind"] == "text":
            return await expense_agent.reply(db, user_id, payload["text"], sent_on, message_id=message["id"])

        if not payload["heard"]:
            return NOT_HEARD
        reply = await expense_agent.reply(db, user_id, payload["heard"], sent_on, voice=True, message_id=message["id"])
        # Nobody checked the transcription, so the user always sees what was heard.
        doubt = " No se oía muy bien." if payload["unclear"] else ""
        return f"{reply}\n\nHe oído: «{shorten(payload['heard'], MAX_HEARD, placeholder='…')}».{doubt}"

    async def failed(self, message: Dict[str, Any], db: Any) -> None:
        """The message was given up. The next one has to be understood knowing that."""
        payload = message["payload"]
        text = payload.get("text") or payload.get("heard")
        user_id = await AccessService(db).user_by_phone(payload["from"])
        if text and user_id:
            await expense_agent.remember_failure(db, user_id, text, message["sent_at"].astimezone(APP_TIMEZONE).date())

    async def _link_phone(self, access: AccessService, number: str, code: str) -> Optional[str]:
        user = await access.link_phone(code, number)
        if not user:
            return WRONG_CODE if self._may_reply_to_stranger(number) else None
        logger.info("WhatsApp number connected")
        # Names the account, so nobody is connected to someone else's without noticing.
        return (
            f"¡Hola{', ' + user['name'] if user['name'] else ''}! "
            f"Tu WhatsApp ya está conectado a la cuenta {user['email']}.\n\n"
            "Escríbeme tus gastos como te salga: «8,40 farmacia» o «ayer 23 € cena». "
            "También puedes mandar una nota de voz."
        )

    async def send(self, number: str, text: str) -> None:
        """Send a message. Raises if Meta does not take it."""
        try:
            await self.client.send_text(number, text[:MAX_TEXT])
        except WhatsAppApiError as e:
            if e.is_auth_error:
                logger.critical("WhatsApp token rejected, the bot cannot reply: %s", e)
            else:
                logger.error("Failed to send WhatsApp reply: %s", e)
            raise
        logger.info("WhatsApp reply sent")


whatsapp_service = WhatsAppService()
