import asyncio
import logging
from datetime import date, datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import httpx
import pytest

from chatbot.intent_detector import IntentDetector
from chatbot.query_spec import QuerySpec
from chatbot.service import ChatbotService
from config.categories import CATEGORIES
from config.settings import local_date_from_epoch
from services import whatsapp_service as module
from services.whatsapp_client import WhatsAppApiError, WhatsAppClient
from utils import spanish
from utils.audio_transcription import TranscriptionResult

MADRID = ZoneInfo("Europe/Madrid")
EXPIRED = {"error": {"message": "The token has expired", "code": 190, "fbtrace_id": "T"}}


def epoch(*args):
    return str(int(datetime(*args, tzinfo=MADRID).timestamp()))


def meta(status, body):
    return WhatsAppClient("token", "1", httpx.MockTransport(lambda request: httpx.Response(status, json=body)))


# Just after midnight in Madrid it is still the previous day in UTC.
@pytest.mark.parametrize("sent, expected", [
    ((2026, 12, 10, 0, 40), date(2026, 12, 10)),
    ((2026, 12, 14, 0, 20), date(2026, 12, 14)),
    ((2027, 1, 1, 0, 5), date(2027, 1, 1)),
    ((2026, 7, 1, 1, 30), date(2026, 7, 1)),
])
def test_message_date_is_the_local_one(sent, expected):
    assert local_date_from_epoch(epoch(*sent)) == expected


@pytest.fixture
def service(monkeypatch):
    svc = module.WhatsAppService()
    saved = []

    async def create(expense, user_id):
        saved.append((expense, user_id))
        return SimpleNamespace(id="1")

    async def user(phone):
        return "user-1"

    svc.expense_service = SimpleNamespace(create_expense=create)
    monkeypatch.setattr(svc, "get_user_by_phone", user)
    monkeypatch.setattr(module, "classify_expense_llm", lambda text, today: {
        "category": "Services", "amount": 30, "datetime": None, "description": "gas"})
    svc.saved = saved
    return svc


def send(service, text, *when):
    asyncio.run(service.process_whatsapp_message(
        {"id": "x", "from": "34600000000", "type": "text", "timestamp": epoch(*when), "text": {"body": text}}))


def test_expense_after_midnight_is_saved_in_euros_on_the_local_day(service):
    service.client = meta(200, {})
    send(service, "Gaste $30 en servicio gas", 2026, 12, 10, 0, 40)
    expense, user_id = service.saved[0]
    assert (expense.date, expense.currency, user_id) == (datetime(2026, 12, 10), "EUR", "user-1")


def test_expired_token_keeps_the_expense_and_logs_the_reason(service, caplog):
    service.client = meta(401, EXPIRED)
    send(service, "Gaste $30 en servicio gas", 2026, 12, 10, 12, 0)
    assert len(service.saved) == 1
    critical = [r for r in caplog.records if r.levelno == logging.CRITICAL]
    assert critical and "The token has expired" in critical[0].getMessage()


def test_client_exposes_meta_error():
    with pytest.raises(WhatsAppApiError) as error:
        asyncio.run(meta(401, EXPIRED).send_text("34600000000", "hi"))
    assert error.value.is_auth_error and error.value.code == 190


# Everyday Spanish that the old keyword filter rejected because it contains "do ".
@pytest.mark.parametrize("question", [
    "cuánto he gastado este mes", "cuánto gasté el sábado pasado", "cuánto gasté en supermercado este mes"])
def test_everyday_questions_reach_the_database(question):
    calls = []

    async def execute(sql, args):
        calls.append(args)
        return [{"total": 10}]

    async def names(user_id):
        return ["Food"]

    async def plan(*args):
        return QuerySpec(operation="total")

    bot = ChatbotService()
    bot.executor = SimpleNamespace(execute=execute, category_names=names)
    bot.planner = SimpleNamespace(plan=plan)

    async def format_(results, q):
        return "€10.00"

    bot.formatter = SimpleNamespace(format=format_)
    answer = asyncio.run(bot.process_message(question, "user-1"))
    assert (answer.intent, answer.answer, calls[0][0]) == ("query", "€10.00", "user-1")


EXPENSES = ["Gaste $9 en uber", "gaste $35 en regalo cumpleaños", "gaste $5.5 en servicio railway",
            "Gaste $30 en servicio gas", "Gaste $22 en cena", "Gaste $60 en gasolina", "Gaste $4 en bar",
            "gaste $11.50", "Gaste $27 en supermercado", "Gaste $20 en suscripción Claude"]


@pytest.mark.parametrize("text", EXPENSES)
def test_typical_messages_are_expenses(text):
    assert IntentDetector().detect(text) == "expense"


@pytest.mark.parametrize("text, intent", [
    ("Pagué la luz de este mes 60", "expense"), ("60 total cena con amigos", "expense"),
    ("gastado 12 total", "expense"), ("Pagado 20 de regalo a Fernando este mes", "expense"),
    ("gaste 20 en cena el 24 de diciembre", "expense"), ("gimnasio 3 meses 90", "expense"),
    ("gastos de más de 50€", "query"), ("mostrame gastos del 24 de diciembre", "query"),
    ("cuánto gasté en los últimos 3 meses", "query"), ("total 2026", "query"), ("¿gasté más de 100 en comida?", "query")])
def test_amount_without_question_wording_is_an_expense(text, intent):
    assert IntentDetector().detect(text) == intent


# Known gaps of the regex detector. Phase 2 replaces it; strict makes a fix show up here.
@pytest.mark.xfail(strict=True, reason="regex intent detection, replaced in phase 2")
@pytest.mark.parametrize("text, intent", [
    ("borra el último gasto", "edit"), ("no, eran 25", "edit"), ("cobré 2000 de sueldo", "income")])
def test_known_intent_gaps(text, intent):
    assert IntentDetector().detect(text) == intent


@pytest.mark.parametrize("model_date, expected", [
    ("2026-17-05", datetime(2026, 12, 10)), ("2026-02-30", datetime(2026, 12, 10)), (None, datetime(2026, 12, 10)),
    ("2026-12-01T10:00:00", datetime(2026, 12, 1))])
def test_impossible_date_does_not_lose_the_expense(service, monkeypatch, model_date, expected):
    monkeypatch.setattr(module, "classify_expense_llm", lambda text, today: {
        "category": "Food", "amount": 30, "datetime": model_date, "description": "super"})
    service.client = meta(200, {})
    send(service, "gaste 30 en super", 2026, 12, 10, 12, 0)
    assert [e.date for e, _ in service.saved] == [expected]


@pytest.mark.parametrize("today, day", [
    (date(2026, 12, 10), "hoy"), (date(2026, 12, 11), "ayer"),
    (date(2026, 12, 20), "10 de diciembre"), (date(2027, 1, 2), "10 de diciembre de 2026"),
])
def test_saved_expense_is_confirmed_in_spanish(service, monkeypatch, today, day):
    replies = []

    async def reply(number, text):
        replies.append(text)

    service.send_whatsapp_reply = reply
    monkeypatch.setattr(module, "local_now", lambda: datetime.combine(today, datetime.min.time()))
    send(service, "Gaste $30 en servicio gas", 2026, 12, 10, 12, 0)
    assert replies == [f"Apuntado: 30,00 € en Servicios.\nGas, {day}."]


def test_every_shared_category_has_a_spanish_name():
    assert {c.name for c in CATEGORIES.values()} <= set(spanish.CATEGORIES)


def test_too_long_question_is_answered_and_never_saved(service):
    replies = []

    async def reply(number, text):
        replies.append(text)

    service.send_whatsapp_reply = reply
    send(service, "cuánto gasté 5 " + "a" * 1000, 2026, 12, 10, 12, 0)
    assert service.saved == [] and "demasiado largo" in replies[0]


def test_voice_note_confirmed_after_midnight_keeps_its_day(service):
    service.client = meta(200, {})
    module.voice_session_store.set_pending("34600000000", module.PendingVoiceExpense(
        user_id="user-1", raw_transcription="gasté 20 en taxi", normalized_text="gasté 20 en taxi",
        avg_logprob=None, created_at=datetime.now(), sent_on=date(2026, 12, 31)))
    send(service, "sí", 2027, 1, 1, 0, 3)
    assert service.saved[0][0].date == datetime(2026, 12, 31)


def voice_note(service, monkeypatch, transcribe):
    replies = []

    async def reply(number, text):
        replies.append(text)

    async def download(media_id):
        return b"ogg"

    async def not_a_question(text, user_id):
        return SimpleNamespace(is_final=False)

    service.send_whatsapp_reply = reply
    service.client = SimpleNamespace(download_media=download)
    monkeypatch.setattr(module, "transcribe_audio_bytes", transcribe)
    monkeypatch.setattr(module, "normalize_expense_transcription", lambda text: text)
    monkeypatch.setattr(
        "chatbot.service.get_chatbot_service", lambda: SimpleNamespace(process_message=not_a_question))
    module.voice_session_store.clear("34600000000")
    asyncio.run(service.process_whatsapp_message({
        "id": "v", "from": "34600000000", "type": "audio", "timestamp": epoch(2026, 12, 10, 12, 0),
        "audio": {"id": "m", "mime_type": "audio/ogg; codecs=opus"}}))
    return replies


def test_voice_note_asks_before_saving(service, monkeypatch):
    replies = voice_note(service, monkeypatch, lambda audio: TranscriptionResult("gasté 20 en taxi", -0.2, False))
    assert len(replies) == 1 and "«gasté 20 en taxi»" in replies[0] and service.saved == []
    send(service, "sí", 2026, 12, 10, 12, 1)
    assert len(service.saved) == 1


def test_silent_voice_note_saves_nothing(service, monkeypatch):
    def silent(audio):
        raise ValueError("No speech in the audio")

    replies = voice_note(service, monkeypatch, silent)
    assert replies == ["No he entendido la nota de voz. Vuelve a enviarla o escríbeme el gasto."]
    assert service.saved == [] and module.voice_session_store.get_pending("34600000000") is None
