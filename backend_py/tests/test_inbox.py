"""
The queue on a real database. The process is "killed" at each step: whatever happens, an
expense is neither lost nor written down twice.
"""

import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from agent.query_executor import QueryExecutor
from database.transaction import open_transaction
from models.expense import ExpenseCreate
from services import inbox as module
from services.expense_service import ExpenseService
from services.inbox import MAX_ATTEMPTS, Inbox
from tests.test_database import pytestmark, run, service  # noqa: F401

SENT = datetime(2026, 12, 30, 12, tzinfo=timezone.utc)


class Killed(BaseException):
    """The process dies: no code of ours runs afterwards."""


class Handler:
    """Writes down one expense per word. `fail` says at which step it breaks, and how."""

    def __init__(self):
        self.sent, self.fail, self.prepared, self.answered, self.given_up = [], {}, 0, [], []

    def step(self, name):
        if self.fail.get(name):
            raise self.fail[name].pop(0) if isinstance(self.fail[name], list) else self.fail[name]

    async def prepare(self, message):
        self.step("prepare")
        self.prepared += "heard" not in message["payload"]
        return {**message["payload"], "heard": True}

    async def answer(self, message, db):
        expenses = service(ExpenseService, db)
        words = message["payload"]["text"].split()
        for item, word in enumerate(words):
            await expenses.create_expense(
                ExpenseCreate(amount=1, category="Food", description=word, date=datetime(2026, 12, 30)), "u",
                source="whatsapp", source_message_id=message["id"], source_item=item)
            self.step("first write")
        self.step("before commit")
        self.answered.append(message["payload"]["text"])
        return f"saved {len(words)}"

    async def failed(self, message, db):
        self.given_up.append(message["payload"]["text"])
        self.step("failed")

    async def send(self, number, text):
        self.step("send")
        self.sent.append(text)
        self.step("after send")


def queue(db):
    handler = Handler()
    return Inbox(handler, db), handler


async def write(inbox, text, message_id="m1", number="34600000000", seconds=0):
    return await inbox.add(message_id, "text", {"from": number, "text": text}, SENT + timedelta(seconds=seconds))


async def expenses(db):
    return [r[0] for r in await db.fetch("SELECT description FROM transactions ORDER BY created_at")]


async def later(db):
    """Time passes: leases expire and retries are due."""
    await db.execute("UPDATE inbound_messages SET locked_until = NOW() - INTERVAL '1 second', next_attempt_at = NOW()")


async def drain(db, inbox, limit=20):
    for _ in range(limit):
        await later(db)
        if not await inbox.work_once():
            return
    raise AssertionError("The queue never ends")


RELEASE = Inbox._release


@pytest.fixture(autouse=True)
def nobody_cleans_up_after_a_kill(monkeypatch):
    async def nothing(self, message):
        pass

    monkeypatch.setattr(Inbox, "_release", nothing)


@pytest.mark.parametrize("step", ["prepare", "first write", "before commit", "send", "after send"])
def test_killed_at_any_step_nothing_is_lost_or_repeated(step):
    async def scenario(db):
        inbox, handler = queue(db)
        await write(inbox, "pan café")
        handler.fail = {step: [Killed()]}
        with pytest.raises(Killed):
            await inbox.work_once()
        assert await expenses(db) == ([] if step in ("prepare", "first write", "before commit") else ["pan", "café"])
        assert not await inbox.work_once()  # still leased to the dead process
        await drain(db, inbox)
        assert await expenses(db) == ["pan", "café"] and handler.answered == ["pan café"]
        # Repeating a reply is harmless, and only happens if it died right after sending it.
        assert handler.sent == ["saved 2"] * (2 if step == "after send" else 1)

    run(scenario)


@pytest.mark.parametrize("step", ["prepare", "first write", "before commit", "send"])
def test_a_failure_is_tried_again_from_zero(step):
    async def scenario(db):
        inbox, handler = queue(db)
        await write(inbox, "pan café")
        handler.fail = {step: [ConnectionError("x"), ConnectionError("x")]}
        await drain(db, inbox)
        assert await expenses(db) == ["pan", "café"] and handler.sent == ["saved 2"] and handler.prepared == 1

    run(scenario)


def test_after_several_failures_the_user_is_told_and_nothing_is_saved():
    async def scenario(db):
        inbox, handler = queue(db)
        await write(inbox, "pan café")
        await write(inbox, "bus", "m2", seconds=5)
        handler.fail = {"first write": [ConnectionError("secret text")] * MAX_ATTEMPTS, "failed": ValueError()}
        await drain(db, inbox)
        assert await expenses(db) == ["bus"] and sorted(handler.sent) == sorted([module.FAILED, "saved 1"])
        row = await db.fetchrow("SELECT * FROM inbound_messages WHERE provider_message_id = 'm1'")
        assert (row["status"], row["last_error"]) == ("failed", "ConnectionError") and handler.given_up == ["pan café"]

    run(scenario)


def test_a_message_that_kills_the_process_does_not_do_it_forever():
    async def scenario(db):
        inbox, handler = queue(db)
        await write(inbox, "pan")
        handler.fail = {"prepare": Killed()}
        for _ in range(MAX_ATTEMPTS):
            await later(db)
            with pytest.raises(Killed):
                await inbox.work_once()
        await drain(db, inbox)
        assert handler.sent == [module.FAILED] and await expenses(db) == []

    run(scenario)


def test_a_reply_that_cannot_be_sent_is_given_up_without_repeating_the_expense():
    async def scenario(db):
        inbox, handler = queue(db)
        await write(inbox, "pan")
        handler.fail = {"send": ConnectionError()}
        await drain(db, inbox)
        assert await expenses(db) == ["pan"] and handler.answered == ["pan"]
        assert await db.fetchval("SELECT reply_text IS NULL AND replied_at IS NULL FROM inbound_messages")

    run(scenario)


def test_a_repeated_delivery_is_stored_once():
    async def scenario(db):
        inbox, handler = queue(db)
        assert sorted(await asyncio.gather(*(write(inbox, "pan") for _ in range(4)))) == [False, False, False, True]
        await drain(db, inbox)
        assert not await write(inbox, "pan")  # also once it is done
        await drain(db, inbox)
        assert await expenses(db) == ["pan"] and handler.sent == ["saved 1"]

    run(scenario)


def test_a_number_is_served_in_order_and_does_not_hold_up_the_others():
    async def scenario(db):
        inbox, handler = queue(db)
        await write(inbox, "second", "m2", seconds=1)
        await write(inbox, "first", "m1")
        await write(inbox, "other", "m3", number="34611111111", seconds=2)
        started, go = asyncio.Event(), asyncio.Event()
        answer = handler.answer

        async def slow(message, db):
            if message["payload"]["text"] == "first":
                started.set()
                await go.wait()
            return await answer(message, db)

        handler.answer = slow
        working = asyncio.create_task(inbox.work_once())
        await started.wait()
        assert await inbox.work_once() and handler.answered == ["other"]
        assert not await inbox.work_once()  # "second" waits for "first"
        go.set()
        await working
        await inbox.work_once()
        assert handler.answered == ["other", "first", "second"]

    run(scenario)


def test_two_workers_on_the_same_message_save_it_once():
    """The first one stops renewing its lease, and is still alive when the second takes the message."""
    async def scenario(db):
        inbox, handler = queue(db)
        await write(inbox, "pan")
        started, go, answer = asyncio.Event(), asyncio.Event(), handler.answer

        async def slow(message, db):
            if not started.is_set():
                started.set()
                await go.wait()
            return await answer(message, db)

        handler.answer = slow
        first = asyncio.create_task(inbox.work_once())
        await started.wait()
        await later(db)
        await inbox.work_once()
        go.set()
        await first
        await drain(db, inbox)
        assert await expenses(db) == ["pan"] and handler.sent == ["saved 1"]

    run(scenario)


def test_an_orderly_stop_leaves_the_message_ready_for_the_next_process(monkeypatch):
    monkeypatch.setattr(Inbox, "_release", RELEASE)

    async def scenario(db):
        inbox, handler = queue(db)
        await write(inbox, "pan")
        started, answer = asyncio.Event(), handler.answer

        async def slow(message, db):
            await answer(message, db)
            started.set()
            await asyncio.sleep(60)

        handler.answer = slow
        await inbox.start()
        await started.wait()
        await inbox.stop()
        assert await expenses(db) == []
        handler.answer = answer
        assert await inbox.work_once()  # without waiting for the lease
        assert await expenses(db) == ["pan"] and handler.sent == ["saved 1"]

    run(scenario)


def test_the_server_stops_even_if_the_database_is_down(monkeypatch):
    monkeypatch.setattr(Inbox, "_release", RELEASE)

    async def scenario(db):
        inbox, handler = queue(db)
        await write(inbox, "pan")
        started, execute = asyncio.Event(), db.execute

        async def slow(message, db):
            started.set()
            await asyncio.sleep(60)

        async def down(*args):
            raise ConnectionError()

        handler.answer = slow
        await inbox.start()
        await started.wait()
        db.execute = down
        await asyncio.wait_for(inbox.stop(), 5)
        db.execute = execute

    run(scenario)


def test_who_lost_the_message_does_not_write_its_text_back():
    async def scenario(db):
        inbox, handler = queue(db)
        await write(inbox, "pan")
        started, go, prepare = asyncio.Event(), asyncio.Event(), handler.prepare

        async def slow(message):
            if not started.is_set():
                started.set()
                await go.wait()
            return await prepare(message)

        handler.prepare = slow
        first = asyncio.create_task(inbox.work_once())
        await started.wait()
        await later(db)
        await inbox.work_once()
        go.set()
        await first
        assert await db.fetchval("SELECT payload IS NULL FROM inbound_messages") and handler.sent == ["saved 1"]

    run(scenario)


def test_text_that_postgres_rejects_is_stored_without_it():
    async def scenario(db):
        inbox, handler = queue(db)
        assert await write(inbox, "pan\x00 caf\ud83dé")
        await drain(db, inbox)
        assert await expenses(db) == ["pan", "café"]

    run(scenario)


def test_the_web_does_not_wait_for_the_bot_to_edit_an_expense(monkeypatch):
    import main

    monkeypatch.setattr(main, "get_neon", lambda: shared["db"])
    shared = {}

    async def scenario(db):
        shared["db"] = db
        expense = await db.fetchval(
            "INSERT INTO transactions (user_id, account_id, type, amount, description) VALUES ('u', $1, 'expense', 5, 'pan') RETURNING id", db.account)
        user = SimpleNamespace(uid="u")
        async with open_transaction(db) as bot:
            await bot.execute("UPDATE transactions SET amount = 6 WHERE id = $1", expense)
            with pytest.raises(main.HTTPException) as busy:
                await asyncio.wait_for(main.delete_expense(str(expense), user), 10)
            assert busy.value.status_code == 409
        assert (await main.update_expense(str(expense), main.ExpenseUpdate(amount=7), user)).amount == 7
        await main.delete_expense(str(expense), user)
        assert (await main.restore_expense(str(expense), user)).amount == 7

    run(scenario)


def test_a_report_sees_what_the_message_has_just_written_and_cannot_write():
    async def scenario(db):
        async with open_transaction(db) as inside:
            await inside.execute("UPDATE users SET name = 'new' WHERE id = 'u'")
            reports = QueryExecutor(inside)
            assert await reports.execute("SELECT name FROM users WHERE id = $1", ["u"]) == [{"name": "new"}]
            with pytest.raises(Exception, match="read-only"):
                await reports.execute("UPDATE users SET name = 'x' WHERE id = $1", ["u"])
            await inside.execute("UPDATE users SET name = 'after' WHERE id = 'u'")  # it can still write
        assert await db.fetchval("SELECT name FROM users WHERE id = 'u'") == "after"

    run(scenario)


def test_messages_are_not_kept_once_answered_and_are_deleted_after_thirty_days():
    async def scenario(db):
        inbox, _ = queue(db)
        await write(inbox, "pan")
        await drain(db, inbox)
        row = await db.fetchrow("SELECT * FROM inbound_messages")
        assert row["payload"] is None and row["reply_text"] is None and row["replied_at"]
        await db.execute("UPDATE inbound_messages SET created_at = NOW() - INTERVAL '31 days'")
        await inbox.forget_old()
        assert await db.fetchval("SELECT count(*) FROM inbound_messages") == 0
        assert await expenses(db) == ["pan"]

    run(scenario)


def test_the_workers_wake_up_with_each_message_and_do_not_ask_when_there_is_nothing(monkeypatch):
    async def scenario(db):
        inbox, handler = queue(db)
        await write(inbox, "before")  # it was waiting when the server started
        await inbox.start()
        await until(lambda: handler.sent)
        await write(inbox, "now", "m2")
        await until(lambda: len(handler.sent) == 2)
        await asyncio.sleep(0.3)
        asked, fetchrow = [], db.fetchrow

        async def count(*args):
            asked.append(args)
            return await fetchrow(*args)

        db.fetchrow = count
        await asyncio.sleep(1)
        assert asked == []  # the server can go to sleep
        await inbox.stop()

    async def until(ready):
        async with asyncio.timeout(10):
            while not ready():
                await asyncio.sleep(0.02)

    run(scenario)
