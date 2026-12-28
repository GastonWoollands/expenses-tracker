"""
Isolates the suite from production: no .env, no real credentials, no network.
"""

import os
import socket
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

for name in list(os.environ):
    if name.startswith(("WHATSAPP_", "GEMINI_", "GOOGLE_", "FIREBASE_")) or name == "API_TOKEN":
        del os.environ[name]
os.environ["DATABASE_URL"] = "postgresql://test:test@invalid.localhost/test"
os.environ["APP_TIMEZONE"] = "Europe/Madrid"

import dotenv  # noqa: E402

dotenv.load_dotenv = lambda *args, **kwargs: False

# Whisper pulls in torch; nothing here transcribes audio.
whisper_stub = types.ModuleType("whisper")
whisper_stub.Whisper = object
sys.modules["whisper"] = whisper_stub


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def blocked(self, address):
        raise AssertionError(f"Test tried to open a network connection to {address}")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket.socket, "connect_ex", blocked)
