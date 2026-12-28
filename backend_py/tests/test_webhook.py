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
    messages, seen = [], set()

    async def process(message):
        messages.append(message)

    monkeypatch.setattr(whatsapp.whatsapp_service, "process_whatsapp_message", process)
    monkeypatch.setattr(whatsapp.whatsapp_service, "is_message_processed", seen.__contains__)
    monkeypatch.setattr(whatsapp.whatsapp_service, "mark_message_processed", seen.add)
    monkeypatch.setenv("WHATSAPP_APP_SECRET", SECRET)
    return messages


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(whatsapp.router)
    return TestClient(app)


@pytest.mark.parametrize("path", ["/webhook", "/whatsapp/webhook"])
def test_signed_message_is_processed_once(client, received, path):
    for _ in range(2):
        assert client.post(path, content=BODY, headers=sign(BODY)).status_code == 200
    assert len(received) == 1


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
    assert ok.status_code == 200 and len(received) == 1
