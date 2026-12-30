"""
WhatsApp service for processing WhatsApp messages and saving expenses
"""

import asyncio
import logging
from datetime import date, datetime, timedelta
from typing import Optional, Dict, Any, List
from collections import defaultdict

from services.access_service import AccessService, link_code_in
from services.expense_service import ExpenseService
from models.expense import ExpenseCreate
from config.settings import DEFAULT_CURRENCY, local_date_from_epoch
from config.transcription import VOICE_CONFIRMATION_ENABLED
from services.whatsapp_client import WhatsAppApiError, WhatsAppClient
from services.voice_session_store import (
    voice_session_store,
    PendingVoiceExpense,
    is_affirmative_reply,
)
from utils.audio_transcription import transcribe_audio_bytes, TranscriptionResult
from utils.transcription_normalizer import normalize_expense_transcription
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

    def _build_confirmation_message(
        self, transcription: TranscriptionResult, normalized_text: str, updated: bool = False
    ) -> str:
        lines = []
        if updated:
            lines.append("Updated transcription.")
        lines.append(f'I heard: "{normalized_text}"')
        if transcription.is_low_confidence:
            lines.append("Note: transcription confidence is low.")
        lines.extend(
            [
                "",
                "Is this correct?",
                "Reply YES to save, or send the corrected text.",
            ]
        )
        return "\n".join(lines)

    async def _handle_pending_confirmation(
        self,
        from_number: str,
        user_id: str,
        message_text: str,
        pending: PendingVoiceExpense,
    ) -> None:
        if is_affirmative_reply(message_text):
            final_text = pending.normalized_text
        else:
            final_text = message_text.strip()

        voice_session_store.clear(from_number)
        await self._process_expense_text(from_number, user_id, final_text, pending.sent_on)

    async def _process_voice_message(
        self, from_number: str, user_id: str, message: dict, sent_on: date
    ) -> None:
        message_type = message.get("type")
        audio_obj = message.get("audio") or message.get("voice")
        if not audio_obj:
            await self.send_whatsapp_reply(
                from_number, "Sorry, I couldn't process the audio message."
            )
            return

        media_id = audio_obj.get("id")
        if not media_id:
            await self.send_whatsapp_reply(
                from_number, "Sorry, I couldn't process the audio message."
            )
            return

        try:
            had_pending = voice_session_store.get_pending(from_number) is not None

            await self.send_whatsapp_reply(from_number, "Transcribing audio...")
            audio_bytes = await self.client.download_media(media_id)

            transcription = await asyncio.to_thread(transcribe_audio_bytes, audio_bytes)
            normalized_text = await asyncio.to_thread(
                normalize_expense_transcription, transcription.text
            )

            from chatbot.service import get_chatbot_service

            chatbot = get_chatbot_service()
            chatbot_response = await chatbot.process_message(normalized_text, user_id)

            if chatbot_response.is_final:
                await self.send_whatsapp_reply(from_number, chatbot_response.answer)
                return

            if VOICE_CONFIRMATION_ENABLED:
                voice_session_store.set_pending(
                    from_number,
                    PendingVoiceExpense(
                        user_id=user_id,
                        raw_transcription=transcription.text,
                        normalized_text=normalized_text,
                        avg_logprob=transcription.avg_logprob,
                        created_at=datetime.now(),
                        sent_on=sent_on,
                    ),
                )
                await self.send_whatsapp_reply(
                    from_number,
                    self._build_confirmation_message(
                        transcription, normalized_text, updated=had_pending
                    ),
                )
                return

            await self._process_expense_text(
                from_number, user_id, normalized_text, sent_on
            )

        except Exception as e:
            logger.error("Error processing %s message: %s", message_type, e)
            await self.send_whatsapp_reply(
                from_number,
                "Sorry, I couldn't understand the audio. Please try again or type your expense.",
            )

    async def _process_expense_text(
        self, from_number: str, user_id: str, message_text: str, sent_on: date
    ) -> None:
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
                f'Sorry, I couldn\'t process that expense. You said: "{message_text}". Please try again.',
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
                f'Sorry, I couldn\'t extract the amount. You said: "{message_text}". Please try again with the amount.',
            )
            return

        try:
            await self.save_expense_to_neon(user_id, category, amount, spent_on, description)

            amount_str = f"{float(amount):.2f}"
            desc = (description or "-").strip()
            if len(desc) > 120:
                desc = desc[:120] + "…"

            confirmation_msg = (
                "Expense saved!\n"
                f"- Category: {category}\n"
                f"- Amount: {amount_str}\n"
                f"- Date: {spent_on}\n"
                f"- Description: {desc}"
            )
            await self.send_whatsapp_reply(from_number, confirmation_msg)

        except Exception as e:
            logger.error("Error saving expense: %s", e)
            await self.send_whatsapp_reply(from_number, "Sorry, I couldn't save that expense. Please try again.")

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
                        "Si tienes invitación, entra en la web y pulsa «Conectar WhatsApp».",
                    )
                return

            if message_type == "text":
                text_object = message.get("text", {})
                message_text = text_object.get("body", "")

                if not message_text:
                    logger.warning("Empty message text received")
                    return

                pending = voice_session_store.get_pending(from_number)
                if pending:
                    await self._handle_pending_confirmation(
                        from_number, user_id, message_text, pending
                    )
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
                    from_number, "Sorry, something went wrong with that message. Please try again."
                )


whatsapp_service = WhatsAppService()
