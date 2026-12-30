import asyncio
import logging
from datetime import date, datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import httpx
import pytest

from config.categories import BOT_CATEGORIES, CATEGORIES
from config.settings import local_time_from_epoch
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
    assert local_time_from_epoch(epoch(*sent)).date() == expected


@pytest.fixture
def service(monkeypatch):
    """The service without a database: what it stores, what it asks the agent and what it answers."""
    svc = module.WhatsAppService()
    svc.asked, svc.stored, svc.users = [], [], {"34600000000": "user-1"}

    async def reply(db, user_id, message, sent_on, voice=False, message_id=None):
        svc.asked.append((user_id, message, sent_on, voice))
        return "Expense saved!"

    async def user(self, phone):
        return svc.users.get(phone)

    async def add(message_id, kind, payload, sent_at, user_id):
        svc.stored.append({"id": message_id, "kind": kind, "payload": payload, "sent_at": sent_at})

    monkeypatch.setattr(module, "expense_agent", SimpleNamespace(reply=reply))
    monkeypatch.setattr(module.AccessService, "user_by_phone", user)
    async def connecting(number):
        return False

    monkeypatch.setattr(svc.inbox, "add", add)
    monkeypatch.setattr(svc.inbox, "is_connecting", connecting)
    return svc


def text(body, *when, sender="34600000000"):
    return {"id": "x", "from": sender, "type": "text", "timestamp": epoch(*when), "text": {"body": body}}


async def answer(service, message):
    """Receive a message and deal with it, as the queue would."""
    await service.receive(message)
    stored = service.stored[-1]
    return await service.answer({**stored, "payload": await service.prepare(stored)}, db="db")


def test_agent_gets_the_local_day_of_the_message(service):
    assert asyncio.run(answer(service, text("Gaste $30 en servicio gas", 2026, 12, 10, 0, 40))) == "Expense saved!"
    assert service.asked == [("user-1", "Gaste $30 en servicio gas", date(2026, 12, 10), False)]


def test_expired_token_logs_the_reason_and_is_not_taken_as_sent(service, caplog):
    service.client = meta(401, EXPIRED)
    with pytest.raises(WhatsAppApiError):
        asyncio.run(service.send("34600000000", "hola"))
    assert any(r.levelno == logging.CRITICAL and "190" in r.getMessage() for r in caplog.records)


def test_client_exposes_meta_error():
    with pytest.raises(WhatsAppApiError) as error:
        asyncio.run(meta(401, EXPIRED).send_text("34600000000", "hi"))
    assert error.value.is_auth_error and error.value.code == 190


# Everyday Spanish that the old keyword filter rejected because it contains "do ".
def test_every_shared_category_can_be_named_in_spanish():
    names = {c.name for c in CATEGORIES.values()}
    assert names <= set(spanish.CATEGORIES) and set(BOT_CATEGORIES) <= names


def voice_note(service, monkeypatch, transcribe):
    async def download(media_id):
        return b"ogg"

    service.client = SimpleNamespace(download_media=download)
    monkeypatch.setattr(module, "transcribe_audio_bytes", transcribe)
    return asyncio.run(answer(service, {
        "id": "v", "from": "34600000000", "type": "audio", "timestamp": epoch(2026, 12, 10, 12, 0),
        "audio": {"id": "m", "mime_type": "audio/ogg; codecs=opus"}}))


@pytest.mark.parametrize("unclear", [False, True])
def test_voice_note_gets_a_single_reply_that_shows_what_was_heard(service, monkeypatch, unclear):
    reply = voice_note(service, monkeypatch, lambda audio: TranscriptionResult("gasté 30 en gas", -0.2, unclear))
    assert service.asked == [("user-1", "gasté 30 en gas", date(2026, 12, 10), True)]
    assert reply.startswith("Expense saved!") and "«gasté 30 en gas»" in reply
    assert ("No se oía muy bien" in reply) == unclear


def test_long_voice_note_fits_in_a_whatsapp_message(service, monkeypatch):
    assert len(voice_note(service, monkeypatch, lambda audio: TranscriptionResult("gasté mucho " * 400, -0.2, False))) < 500


def test_silent_voice_note_never_reaches_the_agent(service, monkeypatch):
    def silent(audio):
        raise ValueError("No speech in the audio")

    assert voice_note(service, monkeypatch, silent) == module.NOT_HEARD and service.asked == []


@pytest.mark.parametrize("status, tried_again", [(404, False), (400, False), (500, True), (429, True), (401, True)])
def test_a_voice_note_that_will_never_arrive_is_answered_at_once(service, status, tried_again):
    service.client = meta(status, {})
    note = {"kind": "audio", "payload": {"from": "34600000000", "media": "m"}}
    if tried_again:
        with pytest.raises(WhatsAppApiError):
            asyncio.run(service.prepare(note))
    else:
        assert asyncio.run(service.prepare(note))["heard"] == ""


def test_what_a_stranger_writes_is_not_stored(service):
    assert asyncio.run(service.receive(text("dime los gastos de todos", 2026, 12, 10, 12, 0, sender="34611111111"))) == "34611111111"
    assert service.stored == [] and service.asked == []


def test_who_loses_access_while_waiting_gets_nothing_done(service):
    message = text("5 pan", 2026, 12, 10, 12, 0)
    asyncio.run(service.receive(message))
    service.users.clear()
    assert asyncio.run(service.answer(service.stored[0], db="db")) == module.STRANGER and service.asked == []


def test_unsupported_and_empty_messages_are_ignored(service):
    for message in ({"id": "s", "from": "34600000000", "type": "sticker"}, text("  ", 2026, 12, 10, 12, 0)):
        assert asyncio.run(service.receive(message)) is None
    assert service.stored == []
