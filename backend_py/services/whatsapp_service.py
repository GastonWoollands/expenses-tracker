"""
WhatsApp service for processing WhatsApp messages and saving expenses
"""

import asyncio
import logging
from datetime import date, datetime, timedelta
from typing import Optional, Dict, Any, List
from collections import defaultdict

from chatbot.correction import Correction, is_delete, may_be_correction, read_correction
from services.access_service import AccessService, link_code_in
from services.expense_service import ExpenseService
from models.expense import ExpenseCreate, ExpenseUpdate
from config.settings import DEFAULT_CURRENCY, local_date_from_epoch, local_now
from services.whatsapp_client import WhatsAppApiError, WhatsAppClient
from utils.audio_transcription import transcribe_audio_bytes
from utils.transcription_normalizer import normalize_expense_transcription
from utils.spanish import format_amount, format_category, format_day
from utils.llm_classifier import classify_expense as classify_expense_llm

logger = logging.getLogger(__name__)

processed_messages = set()
message_timestamps = defaultdict(list)

MAX_STRANGER_REPLIES = 5
stranger_replies: Dict[str, List[datetime]] = defaultdict(list)


def parse_expense_date(value: Any, fallback: date) -> date:
    """Date given by the model, or `fallback` if it is missing or does not exist."""
    try:
        return date.fromisoformat(value[:10])
    except (TypeError, ValueError):
        return fallback


class WhatsAppService:
    """Service for WhatsApp message processing and expense saving"""

    def __init__(self):
        self.expense_service = ExpenseService()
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

    async def classify_expense(self, text: str, today: date) -> Dict[str, Any]:
        try:
            # The SDK call is synchronous: keep it off the event loop.
            return await asyncio.to_thread(classify_expense_llm, text, today)
        except Exception as e:
            logger.error("Error classifying expense: %s", e)
            return {
                "category": "Uncategorized",
                "amount": None,
                "datetime": None,
                "description": None,
            }

    async def save_expense_to_neon(
        self,
        user_id: str,
        category: str,
        amount: float,
        spent_on: date,
        description: str,
    ) -> Any:
        try:
            # Local calendar date at 00:00, the same convention the web app uses.
            expense_date = datetime.combine(spent_on, datetime.min.time())

            expense_data = ExpenseCreate(
                amount=float(amount),
                category=category,
                description=description,
                date=expense_date,
                currency=DEFAULT_CURRENCY,
            )

            expense = await self.expense_service.create_expense(expense_data, user_id)
            logger.info("Expense saved to Neon: %s", expense.id)
            return expense
        except Exception as e:
            logger.error("Error saving expense to Neon: %s", e)
            raise

    async def send_whatsapp_reply(self, to_number: str, message_text: str) -> bool:
        """Send a reply. Never raises: the expense is already saved at this point."""
        try:
            await self.client.send_text(to_number, message_text)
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

    def _describe(self, expense: Any) -> str:
        """"8,40 € en Salud" and, on the next line, "Farmacia, hoy."."""
        text = (expense.description or "").strip()
        if len(text) > 120:
            text = text[:120] + "…"
        day = format_day(expense.date.date(), local_now().date())
        detail = f"{text[0].upper()}{text[1:]}, {day}" if text else day.capitalize()
        return f"{format_amount(expense.amount, expense.currency)} en {format_category(expense.category)}.\n{detail}."

    async def _correct_last_expense(self, user_id: str, text: str) -> Optional[str]:
        """Change or delete the last expense. Returns the reply, or None if the message is not about it."""
        only_delete = is_delete(text)
        if not only_delete and not may_be_correction(text):
            return None
        last = await self.expense_service.get_last_recorded(user_id)
        if only_delete:
            correction = Correction(action="delete")
        else:
            from chatbot.service import get_chatbot_service

            correction = await read_correction(
                text,
                last and {"amount": last.amount, "category": last.category, "description": last.description,
                          "day": last.date.date().isoformat()},
                await get_chatbot_service().category_names(user_id),
                local_now().date(),
            )

        if correction.action == "new_expense":
            return None
        if not last:
            return "No tienes ningún gasto reciente que cambiar. Los anteriores puedes cambiarlos en la web."
        if correction.action == "another_expense":
            return "Desde aquí solo puedo cambiar el último gasto. Los demás puedes cambiarlos en la web."
        if correction.action == "unclear":
            return "No he entendido qué quieres cambiar. Dime, por ejemplo: «no, eran 12», «es de salud» o «borra»."
        if correction.action == "delete":
            await self.expense_service.delete_expense(last.id, user_id)
            return f"Borrado: {self._describe(last)}"

        updated = await self.expense_service.update_expense(
            last.id,
            ExpenseUpdate(
                amount=correction.amount,
                category=correction.category,
                description=correction.description,
                date=datetime.combine(correction.day, datetime.min.time()) if correction.day else None,
            ),
            user_id,
        )
        return f"Corregido: {self._describe(updated)}"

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
            normalized_text = await asyncio.to_thread(
                normalize_expense_transcription, transcription.text
            )

        except Exception as e:
            logger.error("Error processing %s message: %s", message_type, e)
            await self.send_whatsapp_reply(
                from_number,
                "No he entendido la nota de voz. Vuelve a enviarla o escríbeme el gasto.",
            )
            return

        await self._process_expense_text(
            from_number, user_id, normalized_text, sent_on, unclear_audio=transcription.is_low_confidence
        )

    async def _process_expense_text(
        self, from_number: str, user_id: str, message_text: str, sent_on: date,
        unclear_audio: Optional[bool] = None,
    ) -> None:
        """One message in, one reply out. `unclear_audio` is None when the message was typed."""
        try:
            correction = await self._correct_last_expense(user_id, message_text)
        except Exception as e:
            # Never go on to record it: "no, eran 12" would become a second expense.
            logger.error("Error correcting the last expense: %s", type(e).__name__)
            correction = "No he podido corregirlo. Vuelve a enviármelo en un momento."
        if correction:
            await self.send_whatsapp_reply(from_number, correction)
            return

        from chatbot.service import get_chatbot_service

        chatbot = get_chatbot_service()
        chatbot_response = await chatbot.process_message(message_text, user_id)

        if chatbot_response.is_final:
            await self.send_whatsapp_reply(from_number, chatbot_response.answer)
            return

        result = await self.classify_expense(message_text, sent_on)

        if not result or result.get("category") is None:
            await self.send_whatsapp_reply(
                from_number,
                "No he entendido el gasto y no lo he guardado. Escríbelo así: «8,40 farmacia».",
            )
            return

        category = result["category"]
        amount = result["amount"]
        spent_on = parse_expense_date(result.get("datetime"), fallback=sent_on)

        description = result.get("description") or message_text

        try:
            if isinstance(amount, str):
                amount = float(amount.replace(",", "").strip())
        except Exception:
            pass

        if amount is None:
            await self.send_whatsapp_reply(
                from_number,
                "Me falta el importe, así que no lo he guardado. Escríbelo así: «8,40 farmacia».",
            )
            return

        try:
            expense = await self.save_expense_to_neon(user_id, category, amount, spent_on, description)

            confirmation_msg = f"Apuntado: {self._describe(expense)}"
            if unclear_audio is not None:
                # Nobody checked the transcription, so show it and how to put it right.
                doubt = "No se oía muy bien. " if unclear_audio else ""
                confirmation_msg += (
                    f"\n\n{doubt}He oído: «{message_text}». Si no es así, dime «no, eran 12» o «borra»."
                )
            await self.send_whatsapp_reply(from_number, confirmation_msg)

        except Exception as e:
            logger.error("Error saving expense: %s", e)
            await self.send_whatsapp_reply(from_number, "No he podido guardar ese gasto. Vuelve a enviármelo en un momento.")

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

                await self._process_expense_text(from_number, user_id, message_text, sent_on)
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
