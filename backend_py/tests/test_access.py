import asyncio
from datetime import datetime
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

import main
from auth import firebase_auth
from services import whatsapp_service as whatsapp
from services.access_service import link_code_in
from services.whatsapp_client import WhatsAppClient

# Meta signs its webhook, and /whatsapp/send_message has its own token.
WITHOUT_USER = {"/", "/health", "/categories", "/webhook", "/whatsapp/webhook", "/whatsapp/send_message",
                "/{rest_of_path:path}", "/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json"}


def depends_on_user(dependant):
    return any(d.call is firebase_auth.get_current_user or depends_on_user(d) for d in dependant.dependencies)


def test_every_endpoint_checks_who_is_asking():
    unprotected = {r.path for r in main.app.routes if not (hasattr(r, "dependant") and depends_on_user(r.dependant))}
    assert unprotected <= WITHOUT_USER


@pytest.fixture
def api(monkeypatch):
    """The API with a fake Firebase and a fake list of people."""
    people = {"admin": True, "guest": False}

    async def verify(token):
        if token == "bad":
            raise ValueError("expired")
        return {"uid": token, "email": f"{token}@example.com", "email_verified": True}

    async def sign_in(self, uid, email, verified, name=None):
        if uid not in people:
            return None
        return {"id": uid, "email": email, "name": None, "surname": None, "phone_number": "+34600000012",
                "created_at": datetime(2026, 1, 1), "is_admin": people[uid]}

    async def everyone(self):
        return []

    async def no_code(self, user_id):
        return False

    monkeypatch.setattr(firebase_auth.AccessService, "has_link_code", no_code)
    monkeypatch.setattr(firebase_auth.firebase_auth_service, "verify_token", verify)
    monkeypatch.setattr(firebase_auth.AccessService, "sign_in", sign_in)
    monkeypatch.setattr(firebase_auth.AccessService, "people", everyone)
    client = TestClient(main.app)
    return lambda path, token=None: client.get(path, headers={"Authorization": f"Bearer {token}"} if token else {})


@pytest.mark.parametrize("path, token, status, detail", [
    ("/api/v1/whatsapp", None, 401, None),
    ("/api/v1/whatsapp", "bad", 401, None),
    ("/api/v1/whatsapp", "stranger", 403, "not_invited"),
    ("/api/v1/budgets", "stranger", 403, "not_invited"),
    ("/expenses", "stranger", 403, "not_invited"),
    ("/api/v1/people", "guest", 403, "admin_only"),
    ("/api/v1/people", "admin", 200, None),
    ("/api/v1/users/me", "guest", 200, None),
])
def test_who_gets_in(api, path, token, status, detail):
    response = api(path, token)
    assert response.status_code == status
    assert detail is None or response.json()["detail"] == detail


def test_status_shows_only_the_end_of_the_number(api):
    assert api("/api/v1/whatsapp", "guest").json() == {
        "connected": True, "waiting_for_code": False, "phone_ending": "12"}


@pytest.mark.parametrize("text, code", [
    ("Conectar Guita K7M4-Q2XR", "K7M4Q2XR"),
    (" conectar guita k7m4 q2xr ", "K7M4Q2XR"),
    ("12,50 supermercado", None),
    ("quiero conectar guita K7M4-Q2XR", None),
    (None, None),
])
def test_link_message(text, code):
    assert link_code_in(text) == code


@pytest.fixture
def bot(monkeypatch):
    svc = whatsapp.WhatsAppService()
    svc.replies, svc.linked, svc.stored = [], [], []

    async def send(number, text):
        svc.replies.append(text)

    async def link(self, code, phone):
        svc.linked.append((code, phone))
        return {"name": "Ana", "email": "ana@example.com"} if code == "K7M4Q2XR" else None

    async def nobody(self, phone):
        return None

    async def add(message_id, kind, payload, sent_at, user_id):
        svc.stored.append(kind)
        reply = await svc.answer({"id": 1, "kind": kind, "payload": payload, "sent_at": sent_at}, "db")
        if reply:
            await send(payload["from"], reply)

    async def nobody_connecting(number):
        return False

    async def say(text, signed):
        stranger = await svc.receive({"id": "m", "from": "34600000000", "type": "text", "text": {"body": text}}, signed)
        if stranger:
            await svc.reply_to_stranger(stranger)

    monkeypatch.setattr(svc, "send", send)
    monkeypatch.setattr(whatsapp.AccessService, "link_phone", link)
    monkeypatch.setattr(whatsapp.AccessService, "user_by_phone", nobody)
    monkeypatch.setattr(svc.inbox, "add", add)
    monkeypatch.setattr(svc.inbox, "is_connecting", nobody_connecting)
    whatsapp.stranger_replies.clear()
    svc.say = lambda text, signed=True: asyncio.run(say(text, signed))
    return svc


def test_code_connects_the_number_and_names_the_account(bot):
    bot.say("Conectar Guita K7M4-Q2XR")
    assert bot.linked == [("K7M4Q2XR", "34600000000")]
    assert "Ana" in bot.replies[0] and "ana@example.com" in bot.replies[0]


def test_code_is_only_accepted_from_a_message_signed_by_meta(bot):
    bot.say("Conectar Guita K7M4-Q2XR", signed=False)
    assert bot.linked == [] and bot.stored == []


def test_strangers_get_a_few_replies_at_most(bot):
    for _ in range(4):
        bot.say("12,50 supermercado")
        bot.say("Conectar Guita AAAA-AAAA")
    assert len(bot.replies) == whatsapp.MAX_STRANGER_REPLIES
    assert "No he guardado" in bot.replies[0] and "caducado" in bot.replies[1]


def test_bot_number_is_asked_once():
    calls = []

    def answer(request):
        calls.append(request.url)
        return httpx.Response(200, json={"display_phone_number": "+34 600 00 00 00"})

    async def twice():
        client = WhatsAppClient("token", "1", httpx.MockTransport(answer))
        return [await client.display_number(), await client.display_number()]

    assert asyncio.run(twice()) == ["34600000000"] * 2 and len(calls) == 1
