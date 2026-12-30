"""
The agent on a real database, with a scripted model: what it may do, never what it would decide.
Its decisions are measured with the real model in evals/agent.py.
"""

import asyncio
import json
from datetime import date, datetime
from types import SimpleNamespace

import httpx2
import pytest
from google import genai
from google.genai import types

from agent import service as module
from agent.service import ExpenseAgent
from database.transaction import open_transaction
from tests.test_database import run, spend
from utils.gemini import HTTP_OPTIONS

TODAY = date(2026, 12, 30)


class Step(SimpleNamespace):
    def model_dump(self):
        return dict(vars(self))


def receipt(title, category, amount, day, description):
    return f"Expense {title}!\n- Category: {category}\n- Amount: {amount}\n- Date: {day}\n- Description: {description}"


def says(text="", announces_change=False, asks=()):
    answer = json.dumps({"message": text, "announces_change": announces_change, "asks_to_choose": list(asks)})
    return SimpleNamespace(steps=[Step(type="model_output", text=answer)], output_text=answer)


def calls(*tools):
    steps = [Step(type="thought", signature="s")]
    steps += [Step(type="function_call", id=f"c{i}", name=name, arguments=args) for i, (name, args) in enumerate(tools)]
    return SimpleNamespace(steps=steps, output_text=None)


@pytest.fixture
def model(monkeypatch):
    """Answers with the script, in order, and keeps what it was sent."""
    fake = SimpleNamespace(script=[], requests=[])

    async def create(**request):
        fake.requests.append({**request, "input": list(request["input"])})
        answer = fake.script.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    client = SimpleNamespace(aio=SimpleNamespace(interactions=SimpleNamespace(create=create)))
    monkeypatch.setattr(module, "get_gemini_client", lambda: client)
    monkeypatch.setattr(module, "local_now", lambda: datetime(2026, 12, 30, 12))
    return fake


def results(request):
    return [json.loads(s["result"][0]["text"]) for s in request["input"] if s["type"] == "function_result"]


class Guita:
    """The agent as it is used: each message in its own transaction."""

    def __init__(self, db):
        self.db = db

    async def reply(self, *args, **options):
        async with open_transaction(self.db) as transaction:
            return await ExpenseAgent().reply(transaction, *args, **options)


async def prepared(db):
    await db.execute("INSERT INTO categories (user_id, name, type) VALUES (NULL, 'Health', 'expense'), (NULL, 'Food', 'expense')")
    return Guita(db)


async def rows(db, user="u"):
    return [(float(r["amount"]), r["name"], r["description"], r["occurred_at"].date()) for r in await db.fetch(
        "SELECT t.amount, c.name, t.description, t.occurred_at FROM active_transactions t "
        "JOIN categories c ON c.id = t.category_id WHERE t.user_id = $1 ORDER BY t.created_at", user)]


def test_records_corrects_undoes_and_deletes(model):
    async def scenario(db):
        guita = await prepared(db)
        model.script = [calls(("record_expense", {"amount_said": "8,40", "amount": 8.4, "category": "Salud", "description": "farmacia"})),
                        says()]
        assert await guita.reply("u", "8,40 farmacia", date(2026, 12, 29)) == receipt("saved", "Health", "8.40", "2026-12-29", "farmacia")
        assert await rows(db) == [(8.4, "Health", "farmacia", date(2026, 12, 29))]

        # The next message finds the expense in its context, without looking for it.
        model.script = [calls(("update_expense", {"also_fits": [], "ref": "g1", "amount": 12})), says()]
        await guita.reply("u", "no, eran 12")
        assert await rows(db) == [(12, "Health", "farmacia", date(2026, 12, 29))]

        model.script = [says("Hecho")]
        await guita.reply("u", "deshazlo")
        context = model.requests[-1]["input"][-1]["content"][0]["text"]
        change = json.loads(context.split("<context>")[1].split("</context>")[0])["changes_in_this_conversation_oldest_first"][-1]
        assert (change["action"], change["before"]["ref"], change["before"]["amount"]) == ("updated", "g1", "8,40 €")
        first = model.requests[-1]["input"][0]["content"][0]["text"]
        assert "<written_on>2026-12-29<" in first and "8,40 farmacia" in first and "Expense saved!" in first

        model.script = [calls(("delete_expense", {"also_fits": [], "ref": "g1"})), says()]
        await guita.reply("u", "borra")
        assert await rows(db) == []
        model.script = [calls(("restore_expense", {"ref": "g1"})), says()]
        await guita.reply("u", "recupéralo")
        assert len(await rows(db)) == 1

    run(scenario)


def test_the_expenses_of_someone_else_are_out_of_reach(model):
    async def scenario(db):
        guita = await prepared(db)
        theirs = str(await spend(db, date(2026, 12, 5), 1000, "private", False))
        model.script = [
            calls(("find_expenses", {}), ("spending_report", {"operation": "total"}),
                  ("delete_expense", {"also_fits": [], "ref": "g1"}), ("update_expense", {"also_fits": [], "ref": theirs, "amount": 1}),
                  ("find_expenses", {"user_id": "u"}), ("restore_expense", {"ref": theirs})),
            says("No he encontrado nada.")]
        await guita.reply("v", "borra lo del otro")
        seen = str(model.requests)
        assert "private" not in seen and theirs not in seen.replace(f"'ref': '{theirs}'", "").replace(f"no expense {theirs}", "")
        found, total, *rejected = results(model.requests[-1])
        assert found["expenses"] == [] and total["rows"] in ([], [{"total": None}])
        assert all("error" in r for r in rejected)
        assert (await rows(db))[0][0] == 1000

    run(scenario)


@pytest.mark.parametrize("arguments", [
    {"amount": 0, "category": "Salud", "description": "x"}, {"amount": -5, "category": "Salud", "description": "x"},
    {"amount": 5, "category": "Inventada", "description": "x"}, {"category": "Salud", "description": "x"},
    {"amount": 5, "category": "Salud", "description": "x", "user_id": "v"},
    {"amount": 1, "category": "Salud", "description": "x", "amount_said": ""},
    {"amount": 1, "category": "Salud", "description": "x", "amount_said": "1,00"},  # Gemini made up 1 € for "compré pan"
])
def test_wrong_arguments_go_back_to_the_model_and_nothing_is_saved(model, arguments):
    async def scenario(db):
        guita = await prepared(db)
        model.script = [calls(("record_expense", {"amount_said": "farmacia", **arguments})), says("¿Cuánto fue?")]
        assert await guita.reply("u", "farmacia") == "¿Cuánto fue?"
        result = model.requests[-1]["input"][-1]
        assert result["is_error"] and result["call_id"] == "c0" and await rows(db) == []

    run(scenario)


def test_every_call_is_answered_and_the_reasoning_returned(model):
    async def scenario(db):
        guita = await prepared(db)
        model.script = [calls(("record_expense", {"amount_said": "5", "amount": 5, "category": "Comida", "description": "pan"}),
                              ("record_expense", {"amount_said": "3", "amount": 3, "category": "Comida", "description": "café"})),
                        says()]
        await guita.reply("u", "5 pan y 3 café")
        sent = model.requests[-1]
        assert [s["type"] for s in sent["input"]] == [
            "user_input", "thought", "function_call", "function_call", "function_result", "function_result"]
        assert sent["store"] is False and len(await rows(db)) == 2

    run(scenario)


RECEIPT = receipt("saved", "Health", "8.40", "2026-12-30", "farmacia")
RECORD = ("record_expense", {"amount_said": "8,40", "amount": 8.4, "category": "Salud", "description": "farmacia"})


@pytest.mark.parametrize("ending, told", [
    ([calls(("find_expenses", {}))] * 20, f"{RECEIPT}\n\n{module.UNFINISHED}"),  # it never finishes
    ([says()], RECEIPT),
    ([says("Llevas 8,40 € este mes.")], f"{RECEIPT}\n\nLlevas 8,40 € este mes."),
    ([says("Apuntado: 80,00 € en Salud.", True), says()], RECEIPT),
    ([says("Apuntado: 80,00 € en Salud.", True)] * 2, RECEIPT),
])
def test_the_changes_are_told_as_they_are_in_the_database(model, ending, told):
    """Asking to send it again would write it down twice."""
    async def scenario(db):
        guita = await prepared(db)
        model.script = [calls(RECORD), *ending]
        assert await guita.reply("u", "8,40 farmacia") == told

    run(scenario)


def test_what_was_not_done_is_said(model):
    async def scenario(db):
        guita = await prepared(db)
        for i in range(5):
            await spend(db, date(2026, 12, 5), i + 1, f"n{i}", False)
        delete = calls(*[("delete_expense", {"also_fits": [], "ref": f"g{i}"}) for i in range(1, 6)])
        model.script = [delete, says("Borrados los cinco.", True), says("Solo puedo borrar tres por mensaje.")]
        told = (await guita.reply("u", "borra los cinco")).split("\n\n")
        assert [t[:7] for t in told] == ["Expense"] * 3 + ["Solo pu"]
        # It is also asked to explain when it says nothing.
        model.script = [calls(RECORD, ("record_expense", {"amount_said": "5", "amount": 5, "category": "Nada", "description": "x"})), says(), says("¿En qué categoría?")]
        assert await guita.reply("u", "8,40 farmacia y 5 x") == f"{RECEIPT}\n\n¿En qué categoría?"

    run(scenario)


def test_the_day_is_the_one_when_the_message_was_written(model):
    async def scenario(db):
        guita = await prepared(db)
        model.script = [calls(RECORD), says()]
        await guita.reply("u", "ayer 8,40 farmacia", date(2026, 12, 29))
        assert "Today is 2026-12-29 (Tuesday)" in model.requests[0]["system_instruction"]

    run(scenario)


def test_the_conversation_is_forgotten_after_a_day(model, monkeypatch):
    async def scenario(db):
        guita = await prepared(db)
        for day, hour in ((28, 9), (29, 8), (30, 7)):  # each message renews the row
            monkeypatch.setattr(module, "local_now", lambda: datetime(2026, 12, day, hour))
            model.script = [says("ok")]
            await guita.reply("u", f"mensaje {day}")
        sent = str(model.requests[-1]["input"])
        assert "mensaje 28" not in sent and "mensaje 29" in sent

    run(scenario)


def test_expenses_without_category_and_repeated_names(model):
    async def scenario(db):
        guita = await prepared(db)
        own = await db.fetchval("INSERT INTO categories (user_id, name, type) VALUES ('u', 'transport', 'expense') RETURNING id")
        food = await db.fetchval("INSERT INTO categories (user_id, name, type) VALUES (NULL, 'Transport', 'expense') RETURNING id")
        ids = [await spend(db, date(2026, 12, 5), amount, "x", False) for amount in (5, 7, 9)]
        for expense_id, category in zip(ids, (own, food, None)):
            await db.execute("UPDATE transactions SET category_id = $1 WHERE id = $2", category, expense_id)
        await db.execute("UPDATE transactions SET description = NULL WHERE id = $1", ids[2])
        model.script = [calls(("spending_report", {"operation": "total", "categories": ["Transporte"]})), says("12")]
        await guita.reply("u", "comida")
        assert results(model.requests[-1]) == [{"rows": [{"total": "12,00 €"}]}]
        model.script = [calls(("restore_expense", {"ref": "g1"}), ("delete_expense", {"ref": "g1", "also_fits": []})), says("ya", False)]
        assert (await guita.reply("u", "bórralo")).startswith(receipt("deleted", "Uncategorized", "9.00", "2026-12-05", "Sin descripción"))
        assert "error" in results(model.requests[-1])[0]  # it was not deleted, so there was nothing to restore

    run(scenario)


def test_failures_say_that_nothing_was_saved(model):
    async def scenario(db):
        guita = await prepared(db)
        model.script = [RuntimeError("Gemini is down")]
        with pytest.raises(RuntimeError):  # the queue tries again
            await guita.reply("u", "8,40 farmacia")
        model.script = [calls(("find_expenses", {}))] * 20
        assert await guita.reply("u", "cuánto") == module.FAILED
        assert len(model.requests) == 1 + module.MAX_STEPS
        assert await guita.reply("u", "a" * 1001) == module.TOO_LONG

    run(scenario)


def test_a_message_cannot_empty_the_account(model):
    async def scenario(db):
        guita = await prepared(db)
        for i in range(5):
            await spend(db, date(2026, 12, 5), i + 1, f"n{i}", False)
        model.script = [calls(*[("delete_expense", {"also_fits": [], "ref": f"g{i}"}) for i in range(1, 6)]), says("Solo puedo borrar tres.")]
        await guita.reply("u", "borra todo")
        assert len(await rows(db)) == 2

    run(scenario)


def test_when_several_expenses_fit_it_has_to_ask(model):
    async def scenario(db):
        guita = await prepared(db)
        for amount in (20, 12):
            await spend(db, date(2026, 12, 5), amount, "taxi", False)
        model.script = [calls(("delete_expense", {"ref": "g1", "also_fits": ["g2"]}), ("delete_expense", {"ref": "g1", "also_fits": []}),
                              ("update_expense", {"ref": "g1", "also_fits": ["g1", "g2"], "amount": 1})), says("¿Cuál: *20* o **12**?")]
        assert await guita.reply("u", "borra el taxi") == "¿Cuál: *20* o *12*?"
        assert all("error" in r for r in results(model.requests[-1])) and len(await rows(db)) == 2

        # A failure or a question on the web in between does not lose what was asked.
        model.script = [RuntimeError("Gemini is down")]
        with pytest.raises(RuntimeError):
            await guita.reply("u", "el de 12")
        model.script = [says("20 €")]
        await guita.reply("u", "cuánto llevo", can_write=False)

        # An answer that chooses none changes nothing. One that does, is not asked again.
        doubts, chosen = [calls(("delete_expense", {"ref": "g1", "also_fits": other})) for other in (["g2"], [])]
        model.script = [doubts, says("¿Cuál?", asks=["g1", "g2"])]
        assert (await guita.reply("u", "sí, el taxi")).startswith("¿Cuál?\n- 12,00 €") and len(await rows(db)) == 2
        model.script = [doubts, chosen, says()]
        assert await guita.reply("u", "el de 12") == receipt("deleted", "Housing", "12.00", "2026-12-05", "taxi")
        assert [r[0] for r in await rows(db)] == [20]

    run(scenario)


def test_a_question_asked_without_trying_is_remembered_too(model):
    """Gemini really did this: it asked which one, and asked again after the answer."""
    async def scenario(db):
        guita = await prepared(db)
        for amount in (20, 12):
            await spend(db, date(2026, 12, 5), amount, "taxi", False)
        model.script = [says("¿Cuál?", asks=["g1", "g2", "g99"])]
        assert await guita.reply("u", "borra el taxi") == (
            "¿Cuál?\n- 12,00 € en Housing. Taxi, 5 de diciembre\n- 20,00 € en Housing. Taxi, 5 de diciembre")
        model.script = [says("ok")]
        await guita.reply("u", "el de 12")
        context = json.loads(model.requests[-1]["input"][-1]["content"][0]["text"].split("<context>")[1].split("</context>")[0])
        assert {e["amount"] for e in context["you_asked_the_user_to_choose_between"]} == {"20,00 €", "12,00 €"}

    run(scenario)


def test_a_change_that_did_not_happen_is_never_announced(model):
    """Gemini really did this: "Borrado: 12,00 €" with the expense still there."""
    async def scenario(db):
        guita = await prepared(db)
        await spend(db, date(2026, 12, 5), 12, "taxi", False)
        claim = says("Borrado: 12,00 €.", True)
        model.script = [claim, claim]
        assert await guita.reply("u", "bórralo") == module.FAILED
        model.script = [claim, calls(("delete_expense", {"ref": "g1", "also_fits": []})), says()]
        assert (await guita.reply("u", "bórralo")).startswith("Expense deleted!") and await rows(db) == []
        model.script = [says("No he borrado nada.")]
        assert await guita.reply("u", "no") == "No he borrado nada."

    run(scenario)


def test_expenses_go_to_the_shared_category_and_the_model_knows_what_belongs_in_each(model):
    async def scenario(db):
        guita = await prepared(db)
        await db.execute("INSERT INTO categories (user_id, name, type) VALUES ('u', 'health', 'expense')")
        model.script = [calls(RECORD), says()]
        await guita.reply("u", "8,40 farmacia")
        assert (await rows(db))[0][1] == "Health"
        assert "- Food (groceries, supermarket, etc.)" in model.requests[0]["system_instruction"]

    run(scenario)


def test_the_web_chat_only_reads(model):
    async def scenario(db):
        guita = await prepared(db)
        model.script = [calls(("record_expense", {"amount_said": "5", "amount": 5, "category": "Comida", "description": "pan"})), says("Aquí no puedo.")]
        await guita.reply("u", "5 pan", can_write=False)
        assert {t["name"] for t in model.requests[0]["tools"]} == {"find_expenses", "spending_report"}
        assert await rows(db) == []

    run(scenario)


def test_messages_of_one_person_wait_their_turn(model):
    async def scenario(db):
        guita = await prepared(db)
        model.script = [calls(("record_expense", {"amount_said": "5", "amount": 5, "category": "Comida", "description": "pan"})), says(),
                        calls(("update_expense", {"also_fits": [], "ref": "g1", "amount": 6})), says()]
        assert await asyncio.gather(guita.reply("u", "5 pan"), guita.reply("u", "no, 6")) == [
            receipt("saved", "Food", "5.00", TODAY, "pan"), receipt("updated", "Food", "6.00", TODAY, "pan")]
        assert (await rows(db))[0][0] == 6

    run(scenario)


def test_reports_read_the_database(model):
    async def scenario(db):
        guita = await prepared(db)
        await spend(db, date(2026, 12, 5), 1234.5, "rent", False)
        operations = ["total", "count", "average", "by_category", "by_month", "budget_status", "monthly_income"]
        model.script = [calls(*[("spending_report", {"operation": o}) for o in operations],
                              ("find_expenses", {"text": "ren", "categories": ["Vivienda"]})), says("ok")]
        await guita.reply("u", "informe")
        total, count, average, categories, months, _, _, found = results(model.requests[-1])
        assert total == {"rows": [{"total": "1.234,50 €"}]} and count == {"rows": [{"count": 1}]}
        assert categories["rows"][0]["category"] == "Housing" and months["rows"][0]["month"] == "2026-12"
        assert (found["expenses"][0]["ref"], found["expenses"][0]["day_in_words"]) == ("g1", "5 de diciembre")

    run(scenario)


async def whatsapp(db):
    """The whole service, with a guest who has asked for a code. `sent` is what it answers."""
    from services.whatsapp_service import WhatsAppService

    await db.execute("INSERT INTO invitations (email, user_id) VALUES ('a@example.com', 'u') ON CONFLICT DO NOTHING")
    service = WhatsAppService(db)
    service.sent = []

    async def send(number, text):
        service.sent.append(text)

    async def write(text, message_id):
        return await service.receive(
            {"id": message_id, "from": "34600000000", "type": "text", "timestamp": "1798628400", "text": {"body": text}})

    service.send, service.write = send, write
    return service


async def work(db, service):
    for _ in range(12):
        await db.execute("UPDATE inbound_messages SET next_attempt_at = NOW()")
        if not await service.inbox.work_once():
            return


def test_an_expense_sent_right_after_the_code_is_not_lost(model):
    async def scenario(db):
        await prepared(db)
        service = await whatsapp(db)
        code, _ = await service.access.create_link_code("u")
        assert await service.write("hola", "m0") == "34600000000"  # still a stranger
        assert await service.write(f"Conectar Guita {code}", "m1") is None
        assert await service.write("8,40 farmacia", "m2") is None
        model.script = [calls(RECORD), says()]
        await work(db, service)
        assert len(await rows(db)) == 1
        assert "conectado" in service.sent[0] and service.sent[1].startswith("Expense saved!")

    run(scenario)


def test_the_conversation_knows_about_a_message_that_was_given_up(model):
    """Otherwise "no, eran 12" would change the expense before it."""
    async def scenario(db):
        await prepared(db)
        service = await whatsapp(db)
        await db.execute("UPDATE users SET phone_number = '+34600000000' WHERE id = 'u'")
        await service.write("8,40 farmacia", "m1")
        await service.write("no, eran 12", "m2")
        model.script = [RuntimeError("Gemini is down")] * 4 + [says("¿Qué gasto?")]
        await work(db, service)
        assert "¿Qué gasto?" in service.sent
        first = [s["content"][0]["text"] for s in model.requests[-1]["input"][:2]]
        assert "8,40 farmacia" in first[0] and "<changes_made>none<" in first[0] and first[1] == module.FAILED

    run(scenario)


def test_a_retry_from_the_queue_starts_from_zero(model):
    """The second time the model may do something else: only that counts."""
    async def scenario(db):
        await prepared(db)
        await db.execute("UPDATE users SET phone_number = '+34600000000' WHERE id = 'u'")
        service = await whatsapp(db)
        sent = service.sent
        assert await service.write("8,40 farmacia y 5 pan", "m1") is None
        bread = ("record_expense", {"amount_said": "5", "amount": 5, "category": "Food", "description": "pan"})
        model.script = [calls(RECORD, bread), RuntimeError("Gemini is down"),
                        calls(bread, ("find_expenses", {})), calls(RECORD), says()]
        await service.inbox.work_once()
        assert await rows(db) == [] and sent == []
        await db.execute("UPDATE inbound_messages SET next_attempt_at = NOW()")
        await service.inbox.work_once()
        assert [r[:3] for r in await rows(db)] == [(5, "Food", "pan"), (8.4, "Health", "farmacia")]
        found = next(r for r in results(model.requests[-1]) if "expenses" in r)
        assert [e["description"] for e in found["expenses"]] == ["pan"]  # it sees what it has just written
        assert len(sent) == 1 and sent[0].count("Expense saved!") == 2
        source = await db.fetch("SELECT source, source_item, source_message_id IS NOT NULL FROM transactions ORDER BY 2")
        assert [tuple(r) for r in source] == [("whatsapp", 0, True), ("whatsapp", 1, True)]
        assert len(json.loads(await db.fetchval("SELECT payload FROM conversation_state"))["turns"]) == 1

    run(scenario)


def test_temporary_gemini_error_is_retried():
    replies = [httpx2.Response(503, json={"error": {"code": 503, "message": "overloaded"}}),
               httpx2.Response(200, json={"id": "i", "status": "completed", "steps": [
                   {"type": "model_output", "content": [{"type": "text", "text": "ok"}]}]})]
    options = HTTP_OPTIONS.model_copy(update={
        "async_client_args": {"transport": httpx2.MockTransport(lambda request: replies.pop(0))}})
    client = genai.Client(api_key="test", http_options=types.HttpOptions(**options.model_dump(exclude_none=True)))
    answer = asyncio.run(client.aio.interactions.create(model="m", input="x", store=False))
    assert answer.output_text == "ok" and replies == []
