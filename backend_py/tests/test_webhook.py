import hashlib
import hmac
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from routers import whatsapp

SECRET = "app-secret"
BODY = json.dumps({
    "object": "whatsapp_business_account",
    "entry": [{"changes": [{"value": {"messages": [
        {"id": "wamid.1", "from": "34600000000", "type": "text", "text": {"body": "Gaste $9 en uber"}}
    ]}}]}],
}).encode()


def sign(body, secret=SECRET):
    return {"X-Hub-Signature-256": "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()}


@pytest.fixture
def received(monkeypatch):
    messages = []

    async def receive(message, signed=True):
        messages.append((message, signed))

    monkeypatch.setattr(whatsapp.whatsapp_service, "receive", receive)
    monkeypatch.setenv("WHATSAPP_APP_SECRET", SECRET)
    return messages


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(whatsapp.router)
    return TestClient(app)


@pytest.mark.parametrize("path", ["/webhook", "/whatsapp/webhook"])
def test_signed_message_is_received(client, received, path):
    assert client.post(path, content=BODY, headers=sign(BODY)).status_code == 200
    assert [(m["id"], signed) for m, signed in received] == [("wamid.1", True)]


def test_meta_is_not_told_ok_if_the_message_cannot_be_stored(received, monkeypatch):
    async def broken(message):
        raise ConnectionError("database down")

    monkeypatch.setattr(whatsapp.whatsapp_service, "receive", broken)
    app = FastAPI()
    app.include_router(whatsapp.router)
    response = TestClient(app, raise_server_exceptions=False).post("/webhook", content=BODY, headers=sign(BODY))
    assert response.status_code == 500  # Meta tries again for days


@pytest.mark.parametrize("headers", [{}, sign(BODY, "other"), sign(b"tampered"), {"X-Hub-Signature-256": "sha256="}])
def test_unsigned_or_forged_message_is_rejected(client, received, headers):
    assert client.post("/webhook", content=BODY, headers=headers).status_code == 403
    assert received == []


def test_missing_secret_rejects_instead_of_skipping(client, received, monkeypatch):
    monkeypatch.delenv("WHATSAPP_APP_SECRET")
    assert client.post("/webhook", content=BODY, headers=sign(BODY)).status_code == 503
    assert received == []


def test_handshake(client, monkeypatch):
    monkeypatch.setenv("WHATSAPP_VERIFY_TOKEN", "v")
    params = {"hub.mode": "subscribe", "hub.verify_token": "v", "hub.challenge": "123"}
    assert client.get("/webhook", params=params).text == "123"
    assert client.get("/webhook", params={**params, "hub.verify_token": "x"}).status_code == 403


def test_send_message_is_closed_without_a_valid_token(client, received, monkeypatch):
    payload = {"from_number": "34600000000", "message": "Gaste 5"}
    assert client.post("/whatsapp/send_message", json=payload).status_code == 503
    monkeypatch.setenv("API_TOKEN", "t")
    assert client.post("/whatsapp/send_message", json=payload).status_code == 401
    assert received == []
    ok = client.post("/whatsapp/send_message", json=payload, headers={"Authorization": "Bearer t"})
    assert ok.status_code == 200 and [signed for _, signed in received] == [False]
