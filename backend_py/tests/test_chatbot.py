import asyncio
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest
from google import genai
from google.genai import types

from chatbot import query_planner, response_formatter
from chatbot.query_spec import QuerySpec, UnsupportedQuestion
from chatbot.response_formatter import ResponseFormatter
from utils.gemini import HTTP_OPTIONS


def plan(monkeypatch, spec, categories):
    async def generate_content(**kwargs):
        return SimpleNamespace(text=spec.model_dump_json())

    client = SimpleNamespace(aio=SimpleNamespace(models=SimpleNamespace(generate_content=generate_content)))
    monkeypatch.setattr(query_planner, "get_gemini_client", lambda: client)
    return asyncio.run(query_planner.QueryPlanner().plan("q", categories, date(2026, 12, 28)))


def test_category_matches_every_spelling(monkeypatch):
    spec = plan(monkeypatch, QuerySpec(operation="total", categories=["FOOD"]), ["Food", "food", "Travel"])
    assert spec.categories == ["Food", "food"]


def test_unknown_category_is_reported_not_dropped(monkeypatch):
    with pytest.raises(UnsupportedQuestion, match="Pets"):
        plan(monkeypatch, QuerySpec(operation="total", categories=["Food", "Pets"]), ["Food"])


@pytest.mark.parametrize("rows, expected", [
    ([{"currency": "EUR", "total": Decimal("1234.5")}], "1.234,50 €"),
    ([{"currency": "EUR", "total": 10}, {"currency": "USD", "total": 5}], "10,00 € + 5,00 $"),
    ([{"count": 7}], "7 movimientos"),
    ([{"monthly_income": 2000, "currency": "ARS"}], "2.000,00 ARS"),
])
def test_plain_figures_do_not_call_the_model(monkeypatch, rows, expected):
    def forbidden():
        raise AssertionError("called Gemini to format a plain figure")

    monkeypatch.setattr(response_formatter, "get_gemini_client", forbidden)
    assert asyncio.run(ResponseFormatter().format(rows, "q")) == expected


def test_answer_without_the_model_is_readable_and_in_spanish(monkeypatch):
    def down():
        raise RuntimeError("Gemini is down")

    monkeypatch.setattr(response_formatter, "get_gemini_client", down)
    rows = [{"category": "Health", "currency": "EUR", "total": Decimal("8.4"), "count": 1}]
    assert asyncio.run(ResponseFormatter().format(rows, "q")) == "Categoría: Salud\nTotal: 8,40 €\nGastos: 1"
    rows.append({"category": "Mascotas", "currency": "EUR", "total": Decimal("5"), "count": 2})
    assert asyncio.run(ResponseFormatter().format(rows, "q")) == "1. Salud | 8,40 € | 1\n2. Mascotas | 5,00 € | 2"


def test_temporary_gemini_error_is_retried():
    replies = [httpx.Response(503, json={"error": {"code": 503, "message": "overloaded"}}),
               httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "ok"}]}}]})]
    options = HTTP_OPTIONS.model_copy(update={
        "async_client_args": {"transport": httpx.MockTransport(lambda request: replies.pop(0))}})
    client = genai.Client(api_key="test", http_options=types.HttpOptions(**options.model_dump(exclude_none=True)))
    assert asyncio.run(client.aio.models.generate_content(model="m", contents="x")).text == "ok"
