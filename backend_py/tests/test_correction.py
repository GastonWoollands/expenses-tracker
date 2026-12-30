import asyncio
from datetime import date, datetime
from types import SimpleNamespace

import pytest

from chatbot import correction
from chatbot.correction import Correction, is_delete, may_be_correction
from models.expense import Expense
from services import whatsapp_service as module


@pytest.mark.parametrize("text", [
    "borra", "Bórralo.", "borrar", "borra el último", "elimina ese gasto", "no, bórralo", "quita eso", "anúlalo", "borra el último gasto"])
def test_plain_delete_needs_no_model(text):
    assert is_delete(text)


@pytest.mark.parametrize("text", ["borra todo", "borra el gasto de ayer", "borra los gastos de farmacia", "quitamanchas 5"])
def test_other_deletes_are_not_taken_for_the_last_expense(text):
    assert not is_delete(text)


@pytest.mark.parametrize("text, expected", [
    ("no, eran 12", True), ("No. Fueron 12 euros", True), ("es de salud", True), ("cámbialo a 12", True),
    ("perdón, 12", True), ("corrige: 12", True), ("ponlo en comida", True), ("borra el gasto de ayer", True),
    ("8,40 farmacia", False), ("cambio de aceite 45", False), ("notaría 60", False), ("estanco 5", False),
    ("quitamanchas 5", False), ("gasté 12 en taxi", False), ("no sé cuánto he gastado este mes", False),
    ("es mucho lo que gasté?", False), ("cuánto he gastado", False),
])
def test_only_correction_wording_is_sent_to_the_model(text, expected):
    assert may_be_correction(text) is expected


def read(monkeypatch, text="no, x", **answer):
    async def generate_content(**kwargs):
        return SimpleNamespace(text=Correction(**answer).model_dump_json())

    client = SimpleNamespace(aio=SimpleNamespace(models=SimpleNamespace(generate_content=generate_content)))
    monkeypatch.setattr(correction, "get_gemini_client", lambda: client)
    return asyncio.run(correction.read_correction(text, None, ["Food", "Health"], date(2026, 12, 30)))


def test_the_form_is_checked_before_applying_it(monkeypatch):
    assert read(monkeypatch, action="update", category="salud").category == "Health"
    assert read(monkeypatch, action="update", amount=12).amount == 12
    assert read(monkeypatch, action="update").action == "unclear"
    assert read(monkeypatch, action="update", amount=0).action == "unclear"
    assert read(monkeypatch, action="update", amount=12, category="Invented").action == "unclear"


@pytest.mark.parametrize("text, answer, action", [
    ("fueron 5 de bus", {"action": "update", "amount": 5, "description": "bus"}, "new_expense"),
    ("no, 12 en taxi", {"action": "update", "amount": 12, "description": "taxi"}, "update"),
    ("fueron 5", {"action": "update", "amount": 5}, "update"),
    ("no", {"action": "delete"}, "unclear"),
    ("borra todo", {"action": "delete"}, "another_expense"),
    ("no, bórralo por favor", {"action": "delete"}, "delete"),
])
def test_a_misreading_of_the_model_never_loses_an_expense(monkeypatch, text, answer, action):
    """These are mistakes that Gemini really made."""
    assert read(monkeypatch, text=text, **answer).action == action


@pytest.fixture
def bot(monkeypatch):
    svc = module.WhatsAppService()
    svc.replies, svc.calls, svc.answer = [], [], None
    svc.last = Expense(id="1", user_id="u", amount=8.4, category="Health", category_id="c", description="farmacia", currency="EUR",
                       date=datetime(2026, 12, 30), created_at=datetime(2026, 12, 30), updated_at=datetime(2026, 12, 30))

    async def user(phone):
        return "u"

    async def last(user_id):
        return svc.last

    async def delete(expense_id, user_id):
        svc.calls.append(("delete", expense_id, user_id))

    async def update(expense_id, changes, user_id):
        changed = changes.model_dump(exclude_none=True)
        svc.calls.append(("update", expense_id, user_id, changed))
        return svc.last.model_copy(update=changed)

    async def create(expense, user_id):
        svc.calls.append(("create", expense.amount))
        return SimpleNamespace(id="2", **expense.model_dump())

    async def reply(number, text):
        svc.replies.append(text)

    async def understand(text, expense, categories, today):
        if isinstance(svc.answer, Exception):
            raise svc.answer
        return Correction(**svc.answer)

    async def names(user_id):
        return ["Health"]

    async def expense(text, user_id):
        return SimpleNamespace(is_final=False)

    svc.expense_service = SimpleNamespace(
        get_last_recorded=last, delete_expense=delete, update_expense=update, create_expense=create)
    monkeypatch.setattr(svc, "get_user_by_phone", user)
    monkeypatch.setattr(svc, "send_whatsapp_reply", reply)
    monkeypatch.setattr(module, "read_correction", understand)
    monkeypatch.setattr(module, "local_now", lambda: datetime(2026, 12, 30, 12))
    monkeypatch.setattr(module, "classify_expense_llm", lambda text, today: {
        "category": "Transport", "amount": 5, "datetime": None, "description": "bus"})
    monkeypatch.setattr("chatbot.service.get_chatbot_service",
                        lambda: SimpleNamespace(category_names=names, process_message=expense))
    svc.say = lambda text: asyncio.run(svc.process_whatsapp_message(
        {"id": "m", "from": "34600000000", "type": "text", "text": {"body": text}}))
    return svc


def test_correction_changes_only_what_was_said(bot):
    bot.answer = {"action": "update", "amount": 12}
    bot.say("no, eran 12")
    assert bot.calls == [("update", "1", "u", {"amount": 12})]
    assert bot.replies == ["Corregido: 12,00 € en Salud.\nFarmacia, hoy."]


def test_delete_says_what_was_deleted(bot):
    bot.say("borra")
    assert bot.calls == [("delete", "1", "u")]
    assert bot.replies == ["Borrado: 8,40 € en Salud.\nFarmacia, hoy."]


def test_a_new_expense_that_sounds_like_a_correction_is_recorded(bot):
    bot.answer = {"action": "new_expense"}
    bot.say("fueron 5 de bus")
    assert bot.calls == [("create", 5)] and len(bot.replies) == 1


@pytest.mark.parametrize("answer, text", [
    ({"action": "another_expense"}, "solo puedo cambiar el último"), ({"action": "unclear"}, "No he entendido"),
    (RuntimeError("Gemini is down"), "No he podido corregirlo"),
])
def test_in_doubt_nothing_is_changed_or_recorded(bot, answer, text):
    bot.answer = answer
    bot.say("no, 12")
    assert bot.calls == [] and len(bot.replies) == 1 and text in bot.replies[0]


@pytest.mark.parametrize("text", ["borra", "no, eran 12"])
def test_nothing_recent_to_change(bot, text):
    bot.last, bot.answer = None, {"action": "update", "amount": 12}
    bot.say(text)
    assert bot.calls == [] and "ningún gasto reciente" in bot.replies[0]
