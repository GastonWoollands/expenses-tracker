"""
WhatsApp service for processing WhatsApp messages and saving expenses
"""

import asyncio
import logging
from textwrap import shorten
from datetime import date, datetime, timedelta
from typing import Optional, Dict, Any, List
from collections import defaultdict

from agent.service import expense_agent
from services.access_service import AccessService, link_code_in
from config.settings import local_date_from_epoch
from services.whatsapp_client import WhatsAppApiError, WhatsAppClient
from utils.audio_transcription import transcribe_audio_bytes

logger = logging.getLogger(__name__)

processed_messages = set()
message_timestamps = defaultdict(list)

MAX_TEXT = 4096  # WhatsApp rejects longer ones
MAX_HEARD = 300
MAX_STRANGER_REPLIES = 5
stranger_replies: Dict[str, List[datetime]] = defaultdict(list)


class WhatsAppService:
    """Service for WhatsApp message processing and expense saving"""

    def __init__(self):
        self.client = WhatsAppClient()
        self.access = AccessService()

    def is_message_processed(self, message_id: str) -> bool:
        return message_id in processed_messages

    def mark_message_processed(self, message_id: str):
        processed_messages.add(message_id)
        message_timestamps[message_id].append(datetime.now())

        cutoff = datetime.now() - timedelta(hours=24)
        for msg_id, timestamps in list(message_timestamps.items()):
            message_timestamps[msg_id] = [ts for ts in timestamps if ts > cutoff]
            if not message_timestamps[msg_id]:
                del message_timestamps[msg_id]
                if msg_id in processed_messages:
                    processed_messages.remove(msg_id)

    async def get_user_by_phone(self, phone_number: str) -> Optional[str]:
        return await self.access.user_by_phone(phone_number)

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

    async def _link_phone(self, from_number: str, code: str) -> None:
        user = await self.access.link_phone(code, from_number)
        if user:
            logger.info("WhatsApp number connected")
            # Names the account, so nobody is connected to someone else's without noticing.
            await self.send_whatsapp_reply(
                from_number,
                f"¡Hola{', ' + user['name'] if user['name'] else ''}! "
                f"Tu WhatsApp ya está conectado a la cuenta {user['email']}.\n\n"
                "Escríbeme tus gastos como te salga: «8,40 farmacia» o «ayer 23 € cena». "
                "También puedes mandar una nota de voz.",
            )
        elif self._may_reply_to_stranger(from_number):
            await self.send_whatsapp_reply(
                from_number, "Ese código no vale o ha caducado. Pide otro en la web y envíame el mensaje nuevo."
            )

    async def send_whatsapp_reply(self, to_number: str, message_text: str) -> bool:
        """Send a reply. Never raises: the expense is already saved at this point."""
        try:
            await self.client.send_text(to_number, message_text[:MAX_TEXT])
            logger.info("WhatsApp reply sent")
            return True
        except WhatsAppApiError as e:
            if e.is_auth_error:
                logger.critical("WhatsApp token rejected, the bot cannot reply: %s", e)
            else:
                logger.error("Failed to send WhatsApp reply: %s", e)
        except Exception:
            logger.exception("Failed to send WhatsApp reply")
        return False

    async def _process_voice_message(
        self, from_number: str, user_id: str, message: dict, sent_on: date
    ) -> None:
        message_type = message.get("type")
        audio_obj = message.get("audio") or message.get("voice")
        if not audio_obj:
            await self.send_whatsapp_reply(
                from_number, "No he podido abrir la nota de voz. Vuelve a enviarla o escríbeme el gasto."
            )
            return

        media_id = audio_obj.get("id")
        if not media_id:
            await self.send_whatsapp_reply(
                from_number, "No he podido abrir la nota de voz. Vuelve a enviarla o escríbeme el gasto."
            )
            return

        try:
            audio_bytes = await self.client.download_media(media_id)

            transcription = await asyncio.to_thread(transcribe_audio_bytes, audio_bytes)
        except Exception as e:
            logger.error("Error processing %s message: %s", message_type, e)
            await self.send_whatsapp_reply(
                from_number, "No he entendido la nota de voz. Vuelve a enviarla o escríbeme el gasto."
            )
            return

        answer = await expense_agent.reply(user_id, transcription.text, sent_on, voice=True)
        # Nobody checked the transcription, so the user always sees what was heard.
        doubt = " No se oía muy bien." if transcription.is_low_confidence else ""
        heard = shorten(transcription.text, MAX_HEARD, placeholder="…")
        await self.send_whatsapp_reply(from_number, f"{answer}\n\nHe oído: «{heard}».{doubt}")

    async def process_whatsapp_message(self, message: dict):
        from_number = None
        try:
            message_id = message.get("id")
            from_number = message.get("from")
            message_type = message.get("type")
            sent_on = local_date_from_epoch(message.get("timestamp"))

            logger.info("Processing WhatsApp message: id=%s, type=%s", message_id, message_type)

            # Only messages signed by Meta carry an id, and only those prove who is writing.
            code = link_code_in((message.get("text") or {}).get("body")) if message_id else None
            if code:
                await self._link_phone(from_number, code)
                return

            user_id = await self.get_user_by_phone(from_number)
            if not user_id:
                logger.warning("Message from a number that is not connected")
                if self._may_reply_to_stranger(from_number):
                    await self.send_whatsapp_reply(
                        from_number,
                        "No he guardado este mensaje: tu número no está conectado a Guita.\n\n"
                        "Si tienes invitación, entra en la web y abre «WhatsApp» en el menú.",
                    )
                return

            if message_type == "text":
                text_object = message.get("text", {})
                message_text = text_object.get("body", "")

                if not message_text:
                    logger.warning("Empty message text received")
                    return

                await self.send_whatsapp_reply(
                    from_number, await expense_agent.reply(user_id, message_text, sent_on)
                )
                return

            if message_type in ("audio", "voice"):
                await self._process_voice_message(from_number, user_id, message, sent_on)
                return

            logger.info("Ignoring unsupported message type: %s", message_type)

        except Exception as e:
            logger.error("Error processing WhatsApp message: %s", e)
            if from_number:
                await self.send_whatsapp_reply(
                    from_number, "Algo ha fallado con ese mensaje. Vuelve a enviármelo en un momento."
                )


whatsapp_service = WhatsAppService()
